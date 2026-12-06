"""Async SQLAlchemy engine/session helpers and the per-transaction tenant setting."""

from uuid import UUID

from sqlalchemy import text
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

TENANT_SETTING = "app.tenant_id"


def create_engine(
    url: str, *, application_name: str, pool_size: int = 10, max_overflow: int = 10
) -> AsyncEngine:
    return create_async_engine(
        url,
        pool_size=pool_size,
        max_overflow=max_overflow,
        pool_pre_ping=True,
        connect_args={"server_settings": {"application_name": application_name}},
    )


def create_sessionmaker(engine: AsyncEngine) -> async_sessionmaker[AsyncSession]:
    return async_sessionmaker(engine, expire_on_commit=False)


async def set_tenant(session: AsyncSession, tenant_id: UUID) -> None:
    """SET LOCAL app.tenant_id for the current transaction.

    The setting is transaction-scoped, so a pooled connection can never carry one
    request's tenant into the next. Call it inside an open transaction.
    """
    await session.execute(
        text("SELECT set_config(:name, :tenant_id, true)"),
        {"name": TENANT_SETTING, "tenant_id": str(tenant_id)},
    )
