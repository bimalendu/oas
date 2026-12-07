"""The exam migration is reversible and matches the ORM models."""

import asyncio

from alembic import command
from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext
from sqlalchemy import Connection
from sqlalchemy.ext.asyncio import create_async_engine
from testcontainers.community.postgres import PostgresContainer

from app.migrate import alembic_config, upgrade_all
from app.models import SCHEMA, metadata
from oas_common.testing import bootstrap_database, fetch_rows


def _diff(conn: Connection) -> list[object]:
    def include(name: str | None, type_: str, _p: object) -> bool:
        return name == SCHEMA if type_ == "schema" else True

    ctx = MigrationContext.configure(
        conn,
        opts={
            "include_schemas": True,
            "include_name": include,
            "compare_type": True,
            "version_table_schema": SCHEMA,
        },
    )
    return list(compare_metadata(ctx, metadata))


async def test_upgrade_downgrade_upgrade_and_models_match(postgres: PostgresContainer) -> None:
    db = await bootstrap_database(postgres, "oas_exam_migration_check")
    await asyncio.to_thread(upgrade_all, database_url=db.owner_url)
    engine = create_async_engine(db.owner_url)
    try:
        async with engine.connect() as conn:
            assert await conn.run_sync(_diff) == []
        await asyncio.to_thread(command.downgrade, alembic_config("exam", db.owner_url), "base")
        leftovers = await fetch_rows(
            engine,
            "SELECT tablename FROM pg_tables WHERE schemaname = :s "
            "AND tablename <> 'alembic_version'",
            s=SCHEMA,
        )
        assert leftovers == []
        functions = await fetch_rows(
            engine,
            "SELECT proname FROM pg_proc p JOIN pg_namespace n ON n.oid = p.pronamespace "
            "WHERE n.nspname = :s",
            s=SCHEMA,
        )
        assert functions == []
        await asyncio.to_thread(upgrade_all, database_url=db.owner_url)
        async with engine.connect() as conn:
            assert await conn.run_sync(_diff) == []
    finally:
        await engine.dispose()
