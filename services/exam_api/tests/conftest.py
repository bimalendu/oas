"""Fixtures: real Postgres 18 and Valkey (testcontainers); tokens from a local issuer standing in
for identity; a fake content service; and a clock the tests move by hand."""

import asyncio
import base64
from collections.abc import AsyncIterator, Iterator
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any
from uuid import UUID, uuid4

import httpx
import pytest
from fastapi import FastAPI
from pydantic import SecretStr
from sqlalchemy.ext.asyncio import AsyncEngine, create_async_engine
from testcontainers.community.postgres import PostgresContainer
from testcontainers.community.valkey import ValkeyContainer

from app.config import Settings
from app.main import create_app
from app.migrate import upgrade_all
from oas_common import bundle_crypto
from oas_common.auth import SigningKey, StaticKeySource, TokenIssuer, TokenVerifier
from oas_common.bundle_crypto import KeyWrapper
from oas_common.errors import BadRequest
from oas_common.testing import PG_IMAGE, VALKEY_IMAGE, Database, bootstrap_database

BASE_URL = "https://exam.oas.test"
API = "/api/exam/v1"


class FakeClock:
    def __init__(self) -> None:
        self.now = datetime(2027, 3, 1, 9, 0, tzinfo=UTC)

    def __call__(self) -> datetime:
        return self.now

    def advance(self, **kwargs: float) -> None:
        self.now += timedelta(**kwargs)


class FakeContent:
    """Stands in for core-api's internal delivery route."""

    def __init__(self) -> None:
        self.papers: dict[tuple[UUID, UUID], dict[str, Any]] = {}

    async def paper_delivery(self, tenant_id: UUID, paper_id: UUID) -> dict[str, Any]:
        try:
            return self.papers[(tenant_id, paper_id)]
        except KeyError:
            raise BadRequest("Unknown paper") from None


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
async def database(postgres: PostgresContainer) -> Database:
    db = await bootstrap_database(postgres, "oas_exam_test")
    await asyncio.to_thread(upgrade_all, database_url=db.owner_url)
    return db


@pytest.fixture(scope="session")
def signing_key() -> SigningKey:
    return SigningKey.generate()


@pytest.fixture(scope="session")
def issuer(signing_key: SigningKey) -> TokenIssuer:
    return TokenIssuer(
        signing_key, issuer="oas-identity", audience="oas", access_ttl=timedelta(days=3650)
    )


@pytest.fixture(scope="session")
def internal_token() -> SecretStr:
    return SecretStr("internal-test-token")


@pytest.fixture(scope="session")
def kek() -> SecretStr:
    return SecretStr(bundle_crypto.generate_kek_b64())


@pytest.fixture(scope="session")
def settings(
    database: Database, valkey_url: str, internal_token: SecretStr, kek: SecretStr
) -> Settings:
    return Settings(
        env="test",
        log_level="INFO",
        database_url=SecretStr(database.app_url),
        valkey_url=SecretStr(valkey_url),
        internal_token=internal_token,
        bundle_kek=kek,
    )


@pytest.fixture(scope="session")
def clock() -> FakeClock:
    return FakeClock()


@pytest.fixture(scope="session")
def content() -> FakeContent:
    return FakeContent()


@pytest.fixture(scope="session")
async def app(
    settings: Settings, signing_key: SigningKey, clock: FakeClock, content: FakeContent
) -> AsyncIterator[FastAPI]:
    application = create_app(settings, clock=clock)
    application.state.token_verifier = TokenVerifier(
        StaticKeySource({"keys": [signing_key.public_jwk()]}),
        issuer="oas-identity",
        audience="oas",
    )
    application.state.content_client = content
    async with application.router.lifespan_context(application):
        yield application


@pytest.fixture
async def client(app: FastAPI, clock: FakeClock) -> AsyncIterator[httpx.AsyncClient]:
    clock.now = datetime(2027, 3, 1, 9, 0, tzinfo=UTC)
    await app.state.valkey.flushdb()
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url=BASE_URL) as c:
        yield c


@pytest.fixture(scope="session")
async def superuser_engine(database: Database) -> AsyncIterator[AsyncEngine]:
    engine = create_async_engine(
        database.superuser_dsn.replace("postgresql://", "postgresql+asyncpg://")
    )
    yield engine
    await engine.dispose()


@pytest.fixture(scope="session")
def app_engine(app: FastAPI) -> AsyncEngine:
    engine: AsyncEngine = app.state.engine
    return engine


# --- a tenant with a published paper ---------------------------------------------------------


class World:
    """A tenant with an admin, candidates and a two-set paper registered with FakeContent."""

    def __init__(self, issuer: TokenIssuer, content: FakeContent, kek: SecretStr) -> None:
        self.issuer = issuer
        self.tenant_id = uuid4()
        self.admin_id = uuid4()
        self.paper_id = uuid4()
        self.q_single, self.q_multi = uuid4(), uuid4()
        self.section_id = uuid4()
        self.set_keys: dict[UUID, bytes] = {}
        wrapper = KeyWrapper(kek)
        sets = []
        for label in ("A", "B"):
            set_id = uuid4()
            key = bundle_crypto.new_key()
            self.set_keys[set_id] = key
            sets.append(
                {
                    "id": str(set_id),
                    "label": label,
                    "bundle_url": f"/bundles/{self.tenant_id}/{set_id}/abc.bin",
                    "bundle_sha256": "ab" * 32,
                    "wrapped_key": base64.b64encode(wrapper.wrap(key, set_id)).decode(),
                    "items": [
                        {
                            "question_id": str(self.q_single),
                            "section_id": str(self.section_id),
                            "type": "single",
                            "option_keys": ["A", "B", "C", "D"],
                        },
                        {
                            "question_id": str(self.q_multi),
                            "section_id": str(self.section_id),
                            "type": "multiple",
                            "option_keys": ["A", "B", "C", "D"],
                        },
                    ],
                }
            )
        content.papers[(self.tenant_id, self.paper_id)] = {
            "paper_id": str(self.paper_id),
            "title": "Maths",
            "total_marks": str(Decimal("8.00")),
            "sections": [],
            "sets": sets,
        }

    def token(self, user_id: UUID, *roles: str) -> dict[str, str]:
        token = self.issuer.issue_access_token(
            user_id=user_id, tenant_id=self.tenant_id, roles=list(roles)
        )
        return {"Authorization": f"Bearer {token}"}

    @property
    def admin(self) -> dict[str, str]:
        return self.token(self.admin_id, "admin")


@pytest.fixture
def world(issuer: TokenIssuer, content: FakeContent, kek: SecretStr) -> World:
    return World(issuer, content, kek)


@pytest.fixture
def make_world(issuer: TokenIssuer, content: FakeContent, kek: SecretStr) -> Any:
    return lambda: World(issuer, content, kek)
