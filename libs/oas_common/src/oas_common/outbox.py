"""Transactional outbox: events are written in the same transaction as the change.

Each module schema owns an `outbox` table. A Celery beat relay (phase 2) publishes
rows where published_at IS NULL.
"""

from collections.abc import Mapping
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import Column, DateTime, Index, MetaData, Table, Text, func, insert, text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.dialects.postgresql import UUID as PG_UUID
from sqlalchemy.ext.asyncio import AsyncSession


def outbox_table(metadata: MetaData) -> Table:
    return Table(
        "outbox",
        metadata,
        Column("id", PG_UUID(as_uuid=True), primary_key=True),
        Column("tenant_id", PG_UUID(as_uuid=True), nullable=False),
        Column("event_type", Text, nullable=False),
        Column("payload", JSONB, nullable=False),
        Column("created_at", DateTime(timezone=True), nullable=False, server_default=func.now()),
        Column("published_at", DateTime(timezone=True), nullable=True),
        Index(
            "ix_outbox_unpublished",
            "created_at",
            postgresql_where=text("published_at IS NULL"),
        ),
    )


async def emit(
    session: AsyncSession,
    table: Table,
    *,
    tenant_id: UUID,
    event_type: str,
    payload: Mapping[str, Any],
) -> UUID:
    """Queue an event. Payloads carry ids, never PII or answers."""
    event_id = uuid4()
    await session.execute(
        insert(table).values(
            id=event_id, tenant_id=tenant_id, event_type=event_type, payload=dict(payload)
        )
    )
    return event_id
