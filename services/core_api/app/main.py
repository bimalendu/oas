"""core-api application factory: `uvicorn --factory app.main:create_app`."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import timedelta
from typing import Any

import structlog
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from pydantic import SecretStr
from redis.asyncio import Redis
from redis.exceptions import RedisError
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError

from app.config import Settings
from app.modules.content.api import internal_router as content_internal_router
from app.modules.content.api import router as content_router
from app.modules.identity.api import router as identity_router
from app.modules.identity.security import PasswordHasher
from app.modules.results.api import internal_router as results_internal_router
from app.modules.results.api import router as results_router
from oas_common.auth import SigningKey, StaticKeySource, TokenIssuer, TokenVerifier
from oas_common.bundle_crypto import KeyWrapper, generate_kek_b64
from oas_common.db import create_engine, create_sessionmaker
from oas_common.errors import install_error_handlers
from oas_common.logging import configure_logging
from oas_common.middleware import RequestContextMiddleware
from oas_common.outbox import outbox_router
from oas_common.ratelimit import RateLimiter
from oas_common.storage import ObjectStore
from oas_common.telemetry import setup_telemetry

log = structlog.get_logger(__name__)


def load_signing_key(settings: Settings) -> SigningKey:
    if settings.jwt_signing_key_file is not None:
        return SigningKey.from_pem(settings.jwt_signing_key_file.read_bytes())
    if settings.jwt_signing_key is not None:
        return SigningKey.from_pem(settings.jwt_signing_key.get_secret_value().encode())
    if settings.env in ("dev", "test"):
        log.warning("jwt_ephemeral_signing_key", reason="no key configured; tokens die on restart")
        return SigningKey.generate()
    raise RuntimeError("Set OAS_JWT_SIGNING_KEY_FILE or OAS_JWT_SIGNING_KEY in production")


def load_key_wrapper(settings: Settings) -> KeyWrapper:
    if settings.bundle_kek is not None:
        return KeyWrapper(settings.bundle_kek)
    if settings.env in ("dev", "test"):
        log.warning("bundle_kek_ephemeral", reason="no KEK configured; exam-api can't unwrap")
        return KeyWrapper(SecretStr(generate_kek_b64()))
    raise RuntimeError("Set OAS_BUNDLE_KEK in production")


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or Settings()  # values come from OAS_* env vars
    configure_logging(
        service_name=settings.service_name,
        level=settings.log_level,
        json_output=settings.log_json,
        cache_loggers=settings.env != "test",
    )
    signing_key = load_signing_key(settings)
    jwks = {"keys": [signing_key.public_jwk()]}

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        engine = create_engine(
            settings.database_url.get_secret_value(),
            application_name=settings.service_name,
            pool_size=settings.db_pool_size,
            max_overflow=settings.db_max_overflow,
        )
        valkey = Redis.from_url(settings.valkey_url.get_secret_value(), socket_timeout=2.0)
        app.state.engine = engine
        app.state.sessionmaker = create_sessionmaker(engine)
        app.state.valkey = valkey
        app.state.rate_limiter = RateLimiter(valkey)
        if settings.storage_create_buckets:
            store: ObjectStore = app.state.object_store
            for bucket in (settings.storage.media_bucket, settings.storage.bundle_bucket):
                await store.ensure_bucket(bucket)
        log.info("startup")
        try:
            yield
        finally:
            await valkey.aclose()
            await engine.dispose()

    is_prod = settings.env == "prod"
    app = FastAPI(
        title="OAS core-api",
        version="0.1.0",
        lifespan=lifespan,
        docs_url=None if is_prod else "/docs",
        redoc_url=None,
        openapi_url=None if is_prod else "/openapi.json",
    )
    app.state.settings = settings
    app.state.jwks = jwks
    app.state.token_issuer = TokenIssuer(
        signing_key,
        issuer=settings.jwt_issuer,
        audience=settings.jwt_audience,
        access_ttl=timedelta(seconds=settings.access_token_ttl_seconds),
    )
    app.state.token_verifier = TokenVerifier(
        StaticKeySource(jwks), issuer=settings.jwt_issuer, audience=settings.jwt_audience
    )
    app.state.object_store = ObjectStore(settings.storage)
    app.state.key_wrapper = load_key_wrapper(settings)
    app.state.password_hasher = PasswordHasher(
        memory_kib=settings.password_hash_memory_kib,
        iterations=settings.password_hash_iterations,
    )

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

    @app.get("/.well-known/jwks.json", include_in_schema=False)
    async def jwks_endpoint() -> JSONResponse:
        body: dict[str, Any] = app.state.jwks
        return JSONResponse(body, headers={"Cache-Control": "public, max-age=300"})

    app.include_router(identity_router)
    app.include_router(content_router)
    app.include_router(results_router)
    app.include_router(content_internal_router)
    app.include_router(results_internal_router)
    app.include_router(outbox_router(("identity", "content", "results")))
    setup_telemetry(app, service_name=settings.service_name, enabled=settings.otel_enabled)
    return app
