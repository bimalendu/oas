"""Migrations are reversible and match the ORM models."""

import asyncio

from alembic import command
from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext
from sqlalchemy import Connection, MetaData
from sqlalchemy.ext.asyncio import create_async_engine
from testcontainers.community.postgres import PostgresContainer

from app.migrate import MODULES, alembic_config, upgrade_all
from app.modules.content import models as content_models
from app.modules.identity import models as identity_models
from app.modules.results import models as results_models
from tests.helpers import bootstrap_database, fetch_rows

METADATA: dict[str, MetaData] = {
    "identity": identity_models.metadata,
    "content": content_models.metadata,
    "results": results_models.metadata,
}


def _diff(conn: Connection) -> list[object]:
    """Differences between the migrated database and the ORM models, for every module."""
    assert set(METADATA) == set(MODULES)
    diffs: list[object] = []
    for schema, metadata in METADATA.items():

        def include(name: str | None, type_: str, _p: object, schema: str = schema) -> bool:
            return name == schema if type_ == "schema" else True

        ctx = MigrationContext.configure(
            conn,
            opts={
                "include_schemas": True,
                "include_name": include,
                "compare_type": True,
                "version_table_schema": schema,
            },
        )
        diffs += [(schema, d) for d in compare_metadata(ctx, metadata)]
    return diffs


async def test_upgrade_downgrade_upgrade_and_models_match(postgres: PostgresContainer) -> None:
    db = await bootstrap_database(postgres, "oas_migration_check")
    await asyncio.to_thread(upgrade_all, database_url=db.owner_url)

    engine = create_async_engine(db.owner_url)
    try:
        async with engine.connect() as conn:
            assert await conn.run_sync(_diff) == []

        for module in reversed(MODULES):
            await asyncio.to_thread(command.downgrade, alembic_config(module, db.owner_url), "base")
        for schema in MODULES:
            leftovers = await fetch_rows(
                engine,
                "SELECT tablename FROM pg_tables "
                "WHERE schemaname = :s AND tablename <> 'alembic_version'",
                s=schema,
            )
            assert leftovers == [], schema
            functions = await fetch_rows(
                engine,
                "SELECT proname FROM pg_proc p JOIN pg_namespace n ON n.oid = p.pronamespace "
                "WHERE n.nspname = :s",
                s=schema,
            )
            assert functions == [], schema

        await asyncio.to_thread(upgrade_all, database_url=db.owner_url)
        async with engine.connect() as conn:
            assert await conn.run_sync(_diff) == []
    finally:
        await engine.dispose()
