from types import SimpleNamespace
from uuid import UUID, uuid4

import httpx
from fastapi import FastAPI
from pydantic import SecretStr

from oas_common.errors import install_error_handlers
from oas_common.internal import InternalTenant, internal_headers


def make_app(token: str | None) -> FastAPI:
    app = FastAPI()
    app.state.settings = SimpleNamespace(internal_token=SecretStr(token) if token else None)
    install_error_handlers(app)

    @app.get("/internal/v1/whoami")
    async def whoami(tenant: InternalTenant) -> dict[str, str]:
        return {"tenant": str(tenant)}

    return app


async def call(app: FastAPI, headers: dict[str, str]) -> httpx.Response:
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://svc"
    ) as client:
        return await client.get("/internal/v1/whoami", headers=headers)


async def test_valid_token_and_tenant() -> None:
    tenant = uuid4()
    r = await call(make_app("s3cret"), internal_headers(SecretStr("s3cret"), tenant))
    assert r.status_code == 200
    assert UUID(r.json()["tenant"]) == tenant


async def test_wrong_or_missing_token_is_forbidden() -> None:
    app = make_app("s3cret")
    assert (await call(app, internal_headers("wrong", uuid4()))).status_code == 403
    assert (await call(app, {"X-OAS-Tenant-ID": str(uuid4())})).status_code == 403


async def test_unconfigured_token_closes_internal_routes() -> None:
    r = await call(make_app(None), internal_headers("anything", uuid4()))
    assert r.status_code == 403


async def test_tenant_header_is_required() -> None:
    r = await call(make_app("s3cret"), internal_headers("s3cret"))
    assert r.status_code == 422
