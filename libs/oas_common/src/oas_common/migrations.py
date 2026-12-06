"""Shared Alembic env.py logic: one module, one schema, one version table inside it."""

import asyncio
import os
import re

from alembic import context
from sqlalchemy import MetaData, pool, text
from sqlalchemy.engine import Connection
from sqlalchemy.ext.asyncio import create_async_engine

_ROLE = re.compile(r"^[a-z_][a-z0-9_]{0,62}$")


def app_role() -> str:
    """The runtime role that migrations grant privileges to (never the table owner)."""
    role = str(context.config.attributes.get("app_role") or os.environ.get("OAS_DB_APP_ROLE", ""))
    role = role or "oas_app"
    if not _ROLE.match(role):
        raise ValueError(f"unsafe role name: {role!r}")
    return role


def run_env(metadata: MetaData, schema: str) -> None:
    """Run the current Alembic command for `schema`. The URL must use the owner role."""
    config = context.config
    url = config.attributes.get("database_url") or os.environ.get("OAS_MIGRATION_DATABASE_URL")
    if not url:
        raise RuntimeError("Set OAS_MIGRATION_DATABASE_URL (the schema owner's connection URL)")
    if context.is_offline_mode():
        raise RuntimeError("Offline (--sql) migrations are not supported")

    def include_name(name: str | None, type_: str, _parents: object) -> bool:
        return name == schema if type_ == "schema" else True

    def do_run(connection: Connection) -> None:
        connection.execute(text(f'CREATE SCHEMA IF NOT EXISTS "{schema}"'))
        context.configure(
            connection=connection,
            target_metadata=metadata,
            version_table_schema=schema,
            include_schemas=True,
            include_name=include_name,
        )
        with context.begin_transaction():
            context.run_migrations()

    async def run() -> None:
        engine = create_async_engine(str(url), poolclass=pool.NullPool)
        try:
            async with engine.connect() as connection:
                await connection.run_sync(do_run)
                await connection.commit()
        finally:
            await engine.dispose()

    asyncio.run(run())
