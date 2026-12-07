"""results: results, result items, audit log, outbox

Revision ID: 0001
Revises:
Create Date: 2026-12-06

Touches only the results schema. Must be reversible.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql as pg

from oas_common.migrations import app_role
from oas_common.outbox import drop_relay_ddl, relay_ddl
from oas_common.rls import disable_tenant_rls, enable_tenant_rls

revision: str = "0001"
down_revision: str | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

S = "results"
TABLES = ("results", "result_items", "audit_log", "outbox")
GRANTS = {
    "results": "SELECT, INSERT, UPDATE, DELETE",
    "result_items": "SELECT, INSERT, DELETE",
    "audit_log": "SELECT, INSERT",
    "outbox": "SELECT, INSERT",
}


def _uuid(name: str, nullable: bool = False) -> sa.Column:
    return sa.Column(name, pg.UUID(as_uuid=True), nullable=nullable)


def _ts(name: str, nullable: bool = False) -> sa.Column:
    default = None if nullable else sa.func.now()
    return sa.Column(name, sa.DateTime(timezone=True), nullable=nullable, server_default=default)


def upgrade() -> None:
    role = app_role()
    op.create_table(
        "results",
        _uuid("id"),
        _uuid("tenant_id"),
        _uuid("session_id"),
        _uuid("exam_id"),
        _uuid("user_id"),
        _uuid("paper_set_id"),
        sa.Column("score", sa.Numeric(8, 2), nullable=False),
        sa.Column("max_score", sa.Numeric(8, 2), nullable=False),
        sa.Column("section_scores", pg.JSONB(), nullable=False),
        sa.Column("status", sa.Text(), nullable=False),
        sa.Column(
            "visible_to_candidate", sa.Boolean(), nullable=False, server_default=sa.text("true")
        ),
        sa.Column(
            "stored_with_consent", sa.Boolean(), nullable=False, server_default=sa.text("false")
        ),
        _ts("scored_at"),
        sa.PrimaryKeyConstraint("id", name="pk_results"),
        sa.UniqueConstraint("tenant_id", "id", name="uq_results_tenant_id_id"),
        sa.UniqueConstraint("tenant_id", "session_id", name="uq_results_tenant_id_session_id"),
        sa.CheckConstraint("status IN ('final', 'review')", name="ck_results_status"),
        schema=S,
    )
    op.create_index("ix_results_tenant_id_exam_id", "results", ["tenant_id", "exam_id"], schema=S)
    op.create_index("ix_results_user_id", "results", ["user_id"], schema=S)

    op.create_table(
        "result_items",
        _uuid("tenant_id"),
        _uuid("result_id"),
        _uuid("question_id"),
        sa.Column("selected", pg.ARRAY(sa.Text()), nullable=False),
        sa.Column("outcome", sa.Text(), nullable=False),
        sa.Column("marks", sa.Numeric(6, 2), nullable=False),
        sa.PrimaryKeyConstraint("result_id", "question_id", name="pk_result_items"),
        sa.ForeignKeyConstraint(
            ["tenant_id", "result_id"],
            [f"{S}.results.tenant_id", f"{S}.results.id"],
            name="fk_result_items_tenant_id_result_id_results",
            ondelete="CASCADE",
        ),
        sa.CheckConstraint(
            "outcome IN ('correct', 'wrong', 'unanswered')", name="ck_result_items_outcome"
        ),
        schema=S,
    )

    op.create_table(
        "audit_log",
        _uuid("id"),
        _uuid("tenant_id"),
        _uuid("actor_user_id", nullable=True),
        sa.Column("action", sa.Text(), nullable=False),
        sa.Column("target_type", sa.Text(), nullable=False),
        _uuid("target_id", nullable=True),
        sa.Column("details", pg.JSONB(), nullable=False, server_default=sa.text("'{}'::jsonb")),
        _ts("occurred_at"),
        sa.PrimaryKeyConstraint("id", name="pk_audit_log"),
        schema=S,
    )
    op.create_index(
        "ix_audit_log_tenant_id_occurred_at", "audit_log", ["tenant_id", "occurred_at"], schema=S
    )

    op.create_table(
        "outbox",
        _uuid("id"),
        _uuid("tenant_id"),
        sa.Column("event_type", sa.Text(), nullable=False),
        sa.Column("payload", pg.JSONB(), nullable=False),
        _ts("created_at"),
        _ts("published_at", nullable=True),
        sa.PrimaryKeyConstraint("id", name="pk_outbox"),
        schema=S,
    )
    op.create_index(
        "ix_outbox_unpublished",
        "outbox",
        ["created_at"],
        schema=S,
        postgresql_where=sa.text("published_at IS NULL"),
    )

    for table in TABLES:
        for stmt in enable_tenant_rls(S, table):
            op.execute(stmt)
    for stmt in relay_ddl(S, role):
        op.execute(stmt)
    op.execute(f"GRANT USAGE ON SCHEMA {S} TO {role}")
    for table, privileges in GRANTS.items():
        op.execute(f"GRANT {privileges} ON {S}.{table} TO {role}")


def downgrade() -> None:
    role = app_role()
    for table, privileges in GRANTS.items():
        op.execute(f"REVOKE {privileges} ON {S}.{table} FROM {role}")
    op.execute(f"REVOKE USAGE ON SCHEMA {S} FROM {role}")
    for stmt in drop_relay_ddl(S):
        op.execute(stmt)
    for table in TABLES:
        for stmt in disable_tenant_rls(S, table):
            op.execute(stmt)
    for table in reversed(TABLES):
        op.drop_table(table, schema=S)
