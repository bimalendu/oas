"""Test support shared by the services' suites: real Postgres roles and databases, SeaweedFS.

Imported only from tests; it needs the dev requirements (testcontainers, asyncpg, boto3).
"""

import time
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from typing import Any

import asyncpg
import boto3
from botocore.exceptions import BotoCoreError, ClientError
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine
from testcontainers.community.postgres import PostgresContainer
from testcontainers.core.container import DockerContainer

OWNER_ROLE, OWNER_PASSWORD = "oas_owner", "owner-test-pw"
APP_ROLE, APP_PASSWORD = "oas_app", "app-test-pw"
PG_IMAGE = "postgres:18.7"
VALKEY_IMAGE = "valkey/valkey:8.1-alpine"


async def fetch_rows(engine: AsyncEngine, sql: str, **params: Any) -> list[dict[str, Any]]:
    async with engine.connect() as conn:
        result = await conn.execute(text(sql), params)
        return [dict(r) for r in result.mappings()]


@dataclass(frozen=True)
class Database:
    owner_url: str
    app_url: str
    superuser_dsn: str


def _dsn(pg: PostgresContainer, user: str, password: str, db: str) -> str:
    host, port = pg.get_container_host_ip(), pg.get_exposed_port(5432)
    return f"postgresql://{user}:{password}@{host}:{port}/{db}"


async def bootstrap_database(pg: PostgresContainer, name: str) -> Database:
    """Mirror deploy/compose/postgres-init: an owner role for migrations and a
    NOBYPASSRLS application role, then an empty database owned by the owner."""
    superuser = _dsn(pg, "postgres", "postgres", "postgres")
    conn = await asyncpg.connect(superuser)
    try:
        for role, pw, extra in (
            (OWNER_ROLE, OWNER_PASSWORD, ""),
            (APP_ROLE, APP_PASSWORD, " NOSUPERUSER NOBYPASSRLS NOCREATEDB NOCREATEROLE"),
        ):
            exists = await conn.fetchval("SELECT 1 FROM pg_roles WHERE rolname = $1", role)
            if not exists:
                await conn.execute(f"CREATE ROLE {role} LOGIN PASSWORD '{pw}'{extra}")
        await conn.execute(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)')
        await conn.execute(f'CREATE DATABASE "{name}" OWNER {OWNER_ROLE}')
        await conn.execute(f'GRANT CONNECT ON DATABASE "{name}" TO {APP_ROLE}')
    finally:
        await conn.close()
    owner = _dsn(pg, OWNER_ROLE, OWNER_PASSWORD, name)
    app = _dsn(pg, APP_ROLE, APP_PASSWORD, name)
    return Database(
        owner_url=owner.replace("postgresql://", "postgresql+asyncpg://"),
        app_url=app.replace("postgresql://", "postgresql+asyncpg://"),
        superuser_dsn=_dsn(pg, "postgres", "postgres", name),
    )


SEAWEEDFS_IMAGE = "chrislusf/seaweedfs:4.56"


@contextmanager
def seaweedfs_container() -> Iterator[str]:
    """A single-node SeaweedFS with its S3 gateway; yields the endpoint URL once it answers."""
    container = (
        DockerContainer(SEAWEEDFS_IMAGE)
        .with_command("server -dir=/data -s3 -s3.port=8333 -master.volumeSizeLimitMB=64")
        .with_exposed_ports(8333)
    )
    with container:
        endpoint = f"http://{container.get_container_host_ip()}:{container.get_exposed_port(8333)}"
        client = boto3.client(
            "s3",
            endpoint_url=endpoint,
            region_name="us-east-1",
            aws_access_key_id="test",
            aws_secret_access_key="test",
        )
        deadline = time.monotonic() + 90
        while True:
            try:
                client.list_buckets()
                break
            except (BotoCoreError, ClientError):
                if time.monotonic() > deadline:
                    raise
                time.sleep(0.5)
        yield endpoint
