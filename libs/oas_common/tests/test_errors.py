import httpx
from fastapi import FastAPI
from pydantic import BaseModel

from oas_common.errors import NotFound, RateLimited, install_error_handlers


def make_app() -> FastAPI:
    app = FastAPI()
    install_error_handlers(app)

    class Body(BaseModel):
        password: str
        age: int

    @app.get("/missing")
    async def missing() -> None:
        raise NotFound("No such thing")

    @app.get("/slow-down")
    async def slow_down() -> None:
        raise RateLimited(retry_after=7)

    @app.post("/validate")
    async def validate(body: Body) -> None:
        return None

    return app


async def request(method: str, path: str, **kwargs: object) -> httpx.Response:
    transport = httpx.ASGITransport(app=make_app())
    async with httpx.AsyncClient(transport=transport, base_url="http://t") as client:
        return await client.request(method, path, **kwargs)  # type: ignore[arg-type]


async def test_app_error_is_problem_json() -> None:
    r = await request("GET", "/missing")
    assert r.status_code == 404
    assert r.headers["content-type"] == "application/problem+json"
    assert r.json() == {
        "type": "about:blank",
        "title": "Not found",
        "status": 404,
        "code": "not_found",
        "detail": "No such thing",
    }


async def test_rate_limited_sets_retry_after() -> None:
    r = await request("GET", "/slow-down")
    assert r.status_code == 429
    assert r.headers["retry-after"] == "7"


async def test_validation_error_does_not_echo_input() -> None:
    r = await request("POST", "/validate", json={"password": "hunter2-secret", "age": "old"})
    assert r.status_code == 422
    assert "hunter2-secret" not in r.text
    assert r.json()["errors"][0]["loc"] == ["body", "age"]
