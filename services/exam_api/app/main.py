"""exam-api application factory: `uvicorn --factory app.main:create_app`.

The hot path of an exam window (start, autosave, heartbeat, submit). It scales out on its own
and verifies identity's tokens locally through JWKS.
"""

from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from datetime import UTC, datetime

import httpx
import structlog
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from pydantic import SecretStr
from redis.asyncio import Redis
from redis.exceptions import RedisError
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError

from app.api.admin import router as admin_router
from app.api.candidate import router as candidate_router
from app.api.internal import router as internal_router
from app.config import Settings
from app.services.content_client import ContentClient
from oas_common.auth import JWKSKeySource, TokenVerifier
from oas_common.bundle_crypto import KeyWrapper, generate_kek_b64
from oas_common.db import create_engine, create_sessionmaker
from oas_common.errors import install_error_handlers
from oas_common.logging import configure_logging
from oas_common.middleware import RequestContextMiddleware
from oas_common.outbox import outbox_router
from oas_common.telemetry import setup_telemetry

log = structlog.get_logger(__name__)


def utc_now() -> datetime:
    return datetime.now(UTC)


def load_key_wrapper(settings: Settings) -> KeyWrapper:
    if settings.bundle_kek is not None:
        return KeyWrapper(settings.bundle_kek)
    if settings.env in ("dev", "test"):
        log.warning("bundle_kek_ephemeral", reason="no KEK configured; bundles won't open")
        return KeyWrapper(SecretStr(generate_kek_b64()))
    raise RuntimeError("Set OAS_BUNDLE_KEK in production")


def create_app(
    settings: Settings | None = None, *, clock: Callable[[], datetime] = utc_now
) -> FastAPI:
    settings = settings or Settings()
    configure_logging(
        service_name=settings.service_name,
        level=settings.log_level,
        json_output=settings.log_json,
        cache_loggers=settings.env != "test",
    )

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        engine = create_engine(
            settings.database_url.get_secret_value(),
            application_name=settings.service_name,
            pool_size=settings.db_pool_size,
            max_overflow=settings.db_max_overflow,
        )
        valkey = Redis.from_url(settings.valkey_url.get_secret_value(), socket_timeout=2.0)
        http = httpx.AsyncClient()
        app.state.engine = engine
        app.state.sessionmaker = create_sessionmaker(engine)
        app.state.valkey = valkey
        app.state.http = http
        if not hasattr(app.state, "token_verifier"):
            app.state.token_verifier = TokenVerifier(
                JWKSKeySource(settings.jwks_url, http),
                issuer=settings.jwt_issuer,
                audience=settings.jwt_audience,
            )
        if not hasattr(app.state, "content_client"):
            app.state.content_client = ContentClient(
                http, settings.core_api_internal_url, settings.internal_token
            )
        log.info("startup")
        try:
            yield
        finally:
            await http.aclose()
            await valkey.aclose()
            await engine.dispose()

    is_prod = settings.env == "prod"
    app = FastAPI(
        title="OAS exam-api",
        version="0.1.0",
        lifespan=lifespan,
        docs_url=None if is_prod else "/docs",
        redoc_url=None,
        openapi_url=None if is_prod else "/openapi.json",
    )
    app.state.settings = settings
    app.state.clock = clock
    app.state.key_wrapper = load_key_wrapper(settings)

    app.add_middleware(RequestContextMiddleware)
    install_error_handlers(app)

    @app.get("/healthz", include_in_schema=False)
    async def healthz() -> dict[str, str]:
        return {"status": "ok"}

    @app.get("/readyz", include_in_schema=False)
    async def readyz(request: Request) -> JSONResponse:
        checks: dict[str, str] = {}
        try:
            async with request.app.state.engine.connect() as conn:
                await conn.execute(text("SELECT 1"))
            checks["postgres"] = "ok"
        except (SQLAlchemyError, OSError):
            checks["postgres"] = "unavailable"
        try:
            await request.app.state.valkey.ping()
            checks["valkey"] = "ok"
        except (RedisError, OSError):
            checks["valkey"] = "unavailable"
        ok = all(v == "ok" for v in checks.values())
        return JSONResponse({"status": "ok" if ok else "unavailable", **checks}, 200 if ok else 503)

    app.include_router(admin_router)
    app.include_router(candidate_router)
    app.include_router(internal_router)
    app.include_router(outbox_router(("exam",)))
    setup_telemetry(app, service_name=settings.service_name, enabled=settings.otel_enabled)
    return app
