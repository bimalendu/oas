"""Fixtures: real Postgres 18 and Valkey via testcontainers, migrated with Alembic as the
owner role; the app connects as the non-owner `oas_app` role so RLS is always in force."""

import asyncio
import secrets
from collections.abc import AsyncIterator, Callable, Iterator

import httpx
import pytest
from fastapi import FastAPI
from pydantic import SecretStr
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)
from testcontainers.community.postgres import PostgresContainer
from testcontainers.community.valkey import ValkeyContainer

from app.config import Settings
from oas_common.bundle_crypto import generate_kek_b64
from oas_common.storage import StorageSettings
from app.main import create_app
from app.migrate import upgrade_all
from app.modules.identity import services
from app.modules.identity.security import PasswordHasher
from oas_common.auth import SigningKey
from tests.helpers import (
    BASE_URL,
    Database,
    TenantFactory,
    TenantInfo,
    bootstrap_database,
    seaweedfs_container,
)

PG_IMAGE = "postgres:18.7"
VALKEY_IMAGE = "valkey/valkey:8.1-alpine"


@pytest.fixture(scope="session")
def postgres() -> Iterator[PostgresContainer]:
    with PostgresContainer(
        PG_IMAGE, username="postgres", password="postgres", dbname="postgres", driver=None
    ) as container:
        yield container


@pytest.fixture(scope="session")
def valkey_url() -> Iterator[str]:
    with ValkeyContainer(VALKEY_IMAGE) as container:
        yield f"redis://{container.get_container_host_ip()}:{container.get_exposed_port()}/0"


@pytest.fixture(scope="session")
def storage_settings() -> Iterator[StorageSettings]:
    """SeaweedFS's S3 gateway: the same object store self-hosted installs use."""
    with seaweedfs_container() as endpoint:
        yield StorageSettings(
            endpoint_url=endpoint,
            region="us-east-1",
            access_key_id=SecretStr("test"),
            secret_access_key=SecretStr("test"),
            force_path_style=True,
            media_bucket="test-media",
            bundle_bucket="test-bundles",
        )


@pytest.fixture(scope="session")
def internal_token() -> SecretStr:
    return SecretStr(secrets.token_urlsafe(24))


@pytest.fixture(scope="session")
def bundle_kek() -> SecretStr:
    return SecretStr(generate_kek_b64())


@pytest.fixture(scope="session")
async def database(postgres: PostgresContainer) -> Database:
    db = await bootstrap_database(postgres, "oas_test")
    # Alembic's env runs its own event loop, so run it off this one.
    await asyncio.to_thread(upgrade_all, database_url=db.owner_url)
    return db


@pytest.fixture(scope="session")
def signing_key() -> SigningKey:
    return SigningKey.generate()


@pytest.fixture(scope="session")
def settings(
    database: Database,
    valkey_url: str,
    signing_key: SigningKey,
    storage_settings: StorageSettings,
    internal_token: SecretStr,
    bundle_kek: SecretStr,
) -> Settings:
    return Settings(
        env="test",
        log_level="INFO",  # pytest captures stdout; INFO lets tests see access logs
        database_url=SecretStr(database.app_url),
        valkey_url=SecretStr(valkey_url),
        jwt_signing_key=SecretStr(signing_key.private_pem().decode()),
        # Cheap hashing keeps the suite fast; production cost is covered by defaults.
        password_hash_memory_kib=1024,
        password_hash_iterations=1,
        storage=storage_settings,
        storage_create_buckets=True,
        internal_token=internal_token,
        bundle_kek=bundle_kek,
    )


@pytest.fixture(scope="session")
async def app(settings: Settings) -> AsyncIterator[FastAPI]:
    application = create_app(settings)
    async with application.router.lifespan_context(application):
        yield application


@pytest.fixture
async def client(app: FastAPI) -> AsyncIterator[httpx.AsyncClient]:
    await app.state.valkey.flushdb()  # fresh rate-limit counters per test
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url=BASE_URL) as c:
        yield c


@pytest.fixture
async def make_client(app: FastAPI) -> AsyncIterator[Callable[[], httpx.AsyncClient]]:
    """Extra independent clients (separate cookie jars), closed at teardown."""
    clients: list[httpx.AsyncClient] = []

    def factory() -> httpx.AsyncClient:
        c = httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url=BASE_URL)
        clients.append(c)
        return c

    yield factory
    for c in clients:
        await c.aclose()


@pytest.fixture(scope="session")
def app_sessionmaker(app: FastAPI) -> async_sessionmaker[AsyncSession]:
    factory: async_sessionmaker[AsyncSession] = app.state.sessionmaker
    return factory


@pytest.fixture(scope="session")
def app_engine(app: FastAPI) -> AsyncEngine:
    engine: AsyncEngine = app.state.engine
    return engine


@pytest.fixture(scope="session")
async def superuser_engine(database: Database) -> AsyncIterator[AsyncEngine]:
    """Bypasses RLS: only for asserting on stored rows (audit, outbox) in tests."""
    engine = create_async_engine(
        database.superuser_dsn.replace("postgresql://", "postgresql+asyncpg://")
    )
    yield engine
    await engine.dispose()


@pytest.fixture
def tenant_factory(
    app_sessionmaker: async_sessionmaker[AsyncSession], app: FastAPI
) -> TenantFactory:
    hasher: PasswordHasher = app.state.password_hasher

    async def make(fiduciary_role: str = "institution") -> TenantInfo:
        slug = f"t-{secrets.token_hex(4)}"
        email = f"admin@{slug}.test"
        password = secrets.token_urlsafe(16)
        async with app_sessionmaker() as session, session.begin():
            tenant, admin = await services.create_tenant(
                session,
                hasher,
                slug=slug,
                name=f"Tenant {slug}",
                fiduciary_role=fiduciary_role,
                admin_email=email,
                admin_full_name="Admin User",
                admin_password=password,
            )
        return TenantInfo(tenant.id, slug, admin.id, email, password)

    return make
