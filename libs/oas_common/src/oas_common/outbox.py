"""Transactional outbox: events are written in the same transaction as the change.

Each module schema owns an `outbox` table under FORCE RLS. The relay (a Celery beat task in
workers) never connects to Postgres: it calls each service's internal outbox routes, which
read and acknowledge events through two SECURITY DEFINER functions per schema. Those run as
the schema owner, whose own policy on the outbox (and only the outbox) spans every tenant.

Delivery is at least once, in created_at order per schema; consumers must be idempotent.
"""

import re
from collections.abc import Mapping, Sequence
from datetime import datetime
from typing import Annotated, Any
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, Query, Request
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import Column, DateTime, Index, MetaData, Table, Text, func, insert, text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.dialects.postgresql import UUID as PG_UUID
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from oas_common.errors import NotFound
from oas_common.internal import INTERNAL_PREFIX, require_internal

_IDENT = re.compile(r"^[a-z_][a-z0-9_]{0,62}$")
RELAY_POLICY = "outbox_relay"
MAX_BATCH = 500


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


# --- relay DDL (used by each module's migration) -----------------------------------------


def _ident(name: str) -> str:
    if not _IDENT.match(name):
        raise ValueError(f"unsafe SQL identifier: {name!r}")
    return name


def relay_ddl(schema: str, app_role: str) -> list[str]:
    s, role = _ident(schema), _ident(app_role)
    return [
        # Only the owner role gets a cross-tenant policy, and only on the outbox.
        f"CREATE POLICY {RELAY_POLICY} ON {s}.outbox FOR ALL TO CURRENT_USER "
        "USING (true) WITH CHECK (true)",
        f"""
        CREATE FUNCTION {s}.outbox_pending(p_limit integer)
        RETURNS TABLE (id uuid, tenant_id uuid, event_type text, payload jsonb,
                       created_at timestamptz)
        LANGUAGE sql STABLE SECURITY DEFINER
        SET search_path = pg_catalog, pg_temp
        AS $$
            SELECT o.id, o.tenant_id, o.event_type, o.payload, o.created_at
            FROM {s}.outbox o
            WHERE o.published_at IS NULL
            ORDER BY o.created_at, o.id
            LIMIT least(greatest(p_limit, 1), {MAX_BATCH})
        $$
        """,
        f"""
        CREATE FUNCTION {s}.outbox_mark_published(p_ids uuid[]) RETURNS integer
        LANGUAGE sql VOLATILE SECURITY DEFINER
        SET search_path = pg_catalog, pg_temp
        AS $$
            WITH done AS (
                UPDATE {s}.outbox SET published_at = now()
                WHERE id = ANY(p_ids) AND published_at IS NULL
                RETURNING 1
            )
            SELECT count(*)::integer FROM done
        $$
        """,
        f"REVOKE ALL ON FUNCTION {s}.outbox_pending(integer) FROM PUBLIC",
        f"REVOKE ALL ON FUNCTION {s}.outbox_mark_published(uuid[]) FROM PUBLIC",
        f"GRANT EXECUTE ON FUNCTION {s}.outbox_pending(integer) TO {role}",
        f"GRANT EXECUTE ON FUNCTION {s}.outbox_mark_published(uuid[]) TO {role}",
    ]


def drop_relay_ddl(schema: str) -> list[str]:
    s = _ident(schema)
    return [
        f"DROP FUNCTION IF EXISTS {s}.outbox_mark_published(uuid[])",
        f"DROP FUNCTION IF EXISTS {s}.outbox_pending(integer)",
        f"DROP POLICY IF EXISTS {RELAY_POLICY} ON {s}.outbox",
    ]


# --- relay routes --------------------------------------------------------------------------


class OutboxEvent(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: UUID
    tenant_id: UUID
    event_type: str
    payload: dict[str, Any]
    created_at: datetime


class OutboxAck(BaseModel):
    model_config = ConfigDict(extra="forbid")

    ids: list[UUID] = Field(max_length=MAX_BATCH)


class OutboxAckResult(BaseModel):
    published: int


def outbox_router(schemas: Sequence[str]) -> APIRouter:
    """POST {INTERNAL_PREFIX}/outbox/{schema}/pending and .../ack for the given schemas.

    The app must set `app.state.sessionmaker`.
    """
    allowed = frozenset(_ident(s) for s in schemas)
    router = APIRouter(
        prefix=f"{INTERNAL_PREFIX}/outbox",
        tags=["internal"],
        dependencies=[Depends(require_internal)],
        include_in_schema=False,
    )

    def _schema(schema: str) -> str:
        if schema not in allowed:
            raise NotFound("Unknown outbox")
        return schema

    def _factory(request: Request) -> async_sessionmaker[AsyncSession]:
        factory: async_sessionmaker[AsyncSession] = request.app.state.sessionmaker
        return factory

    @router.post("/{schema}/pending", response_model=list[OutboxEvent])
    async def pending(
        schema: str,
        request: Request,
        limit: Annotated[int, Query(ge=1, le=MAX_BATCH)] = 100,
    ) -> list[OutboxEvent]:
        s = _schema(schema)
        async with _factory(request)() as session, session.begin():
            rows = await session.execute(
                text(f"SELECT * FROM {s}.outbox_pending(:limit)"), {"limit": limit}
            )
            return [OutboxEvent.model_validate(dict(r)) for r in rows.mappings()]

    @router.post("/{schema}/ack", response_model=OutboxAckResult)
    async def ack(schema: str, body: OutboxAck, request: Request) -> OutboxAckResult:
        s = _schema(schema)
        async with _factory(request)() as session, session.begin():
            result = await session.execute(
                text(f"SELECT {s}.outbox_mark_published(CAST(:ids AS uuid[]))"),
                {"ids": list(body.ids)},
            )
            return OutboxAckResult(published=int(result.scalar_one()))

    return router
