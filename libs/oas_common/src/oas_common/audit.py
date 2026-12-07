"""Per-module append-only audit log (each schema owns its own `audit_log` table).

Rows hold ids, action names and codes only: never PII, question text or answers.
"""

from collections.abc import Mapping
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import Column, DateTime, Index, MetaData, Table, Text, func, insert, text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.dialects.postgresql import UUID as PG_UUID
from sqlalchemy.ext.asyncio import AsyncSession


def audit_table(metadata: MetaData) -> Table:
    return Table(
        "audit_log",
        metadata,
        Column("id", PG_UUID(as_uuid=True), primary_key=True),
        Column("tenant_id", PG_UUID(as_uuid=True), nullable=False),
        Column("actor_user_id", PG_UUID(as_uuid=True), nullable=True),
        Column("action", Text, nullable=False),
        Column("target_type", Text, nullable=False),
        Column("target_id", PG_UUID(as_uuid=True), nullable=True),
        Column("details", JSONB, nullable=False, server_default=text("'{}'::jsonb")),
        Column("occurred_at", DateTime(timezone=True), nullable=False, server_default=func.now()),
        Index("ix_audit_log_tenant_id_occurred_at", "tenant_id", "occurred_at"),
    )


async def record(
    session: AsyncSession,
    table: Table,
    *,
    tenant_id: UUID,
    actor_user_id: UUID | None,
    action: str,
    target_type: str,
    target_id: UUID | None,
    details: Mapping[str, Any] | None = None,
) -> None:
    await session.execute(
        insert(table).values(
            id=uuid4(),
            tenant_id=tenant_id,
            actor_user_id=actor_user_id,
            action=action,
            target_type=target_type,
            target_id=target_id,
            details=dict(details or {}),
        )
    )
