"""exam: exams, paper sets, enrolments, sessions, responses, session events, audit, outbox

Revision ID: 0001
Revises:
Create Date: 2026-12-06

Touches only the exam schema. Must be reversible.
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

S = "exam"
TABLES = (
    "exams",
    "exam_paper_sets",
    "enrolments",
    "sessions",
    "responses",
    "session_events",
    "audit_log",
    "outbox",
)
GRANTS = {
    "exams": "SELECT, INSERT, UPDATE, DELETE",
    "exam_paper_sets": "SELECT, INSERT",
    "enrolments": "SELECT, INSERT, DELETE",
    "sessions": "SELECT, INSERT, UPDATE",
    "responses": "SELECT, INSERT, UPDATE",
    "session_events": "SELECT, INSERT",
    "audit_log": "SELECT, INSERT",
    "outbox": "SELECT, INSERT",
}
EVENT_TYPES = (
    "visibility_hidden",
    "visibility_visible",
    "window_blur",
    "fullscreen_exit",
    "offline",
    "device_switch",
    "device_switch_requested",
    "late_sync",
)


def _uuid(name: str, nullable: bool = False) -> sa.Column:
    return sa.Column(name, pg.UUID(as_uuid=True), nullable=nullable)


def _ts(name: str, nullable: bool = False, default: bool = True) -> sa.Column:
    server_default = sa.func.now() if default and not nullable else None
    return sa.Column(
        name, sa.DateTime(timezone=True), nullable=nullable, server_default=server_default
    )


def _fk(
    table: str, cols: list[str], ref: str, ref_cols: list[str], ondelete: str
) -> sa.ForeignKeyConstraint:
    return sa.ForeignKeyConstraint(
        ["tenant_id", *cols],
        [f"{S}.{ref}.tenant_id", *(f"{S}.{ref}.{c}" for c in ref_cols)],
        name=f"fk_{table}_tenant_id_{'_'.join(cols)}_{ref}",
        ondelete=ondelete,
    )


def upgrade() -> None:
    role = app_role()

    op.create_table(
        "exams",
        _uuid("id"),
        _uuid("tenant_id"),
        sa.Column("title", sa.Text(), nullable=False),
        _uuid("paper_id"),
        _ts("window_start", default=False),
        _ts("window_end", default=False),
        sa.Column("duration_seconds", sa.Integer(), nullable=False),
        sa.Column(
            "offline_grace_seconds", sa.Integer(), nullable=False, server_default=sa.text("300")
        ),
        sa.Column("rules", pg.JSONB(), nullable=False),
        sa.Column("proctoring_level", sa.Text(), nullable=False, server_default="off"),
        sa.Column("total_marks", sa.Numeric(8, 2), nullable=False),
        _uuid("created_by"),
        _ts("created_at"),
        sa.PrimaryKeyConstraint("id", name="pk_exams"),
        sa.UniqueConstraint("tenant_id", "id", name="uq_exams_tenant_id_id"),
        sa.CheckConstraint("window_end > window_start", name="ck_exams_window"),
        sa.CheckConstraint("duration_seconds > 0", name="ck_exams_duration"),
        sa.CheckConstraint("offline_grace_seconds >= 0", name="ck_exams_offline_grace"),
        sa.CheckConstraint("proctoring_level IN ('off')", name="ck_exams_proctoring_level"),
        schema=S,
    )

    op.create_table(
        "exam_paper_sets",
        _uuid("tenant_id"),
        _uuid("exam_id"),
        _uuid("paper_set_id"),
        sa.Column("label", sa.Text(), nullable=False),
        sa.Column("bundle_url", sa.Text(), nullable=False),
        sa.Column("bundle_sha256", sa.Text(), nullable=False),
        sa.Column("wrapped_key", sa.LargeBinary(), nullable=False),
        sa.Column("items", pg.JSONB(), nullable=False),
        sa.PrimaryKeyConstraint("exam_id", "paper_set_id", name="pk_exam_paper_sets"),
        sa.UniqueConstraint(
            "tenant_id",
            "exam_id",
            "paper_set_id",
            name="uq_exam_paper_sets_tenant_id_exam_id_paper_set_id",
        ),
        _fk("exam_paper_sets", ["exam_id"], "exams", ["id"], "CASCADE"),
        schema=S,
    )

    op.create_table(
        "enrolments",
        _uuid("id"),
        _uuid("tenant_id"),
        _uuid("exam_id"),
        _uuid("user_id"),
        _uuid("paper_set_id"),
        _ts("created_at"),
        sa.PrimaryKeyConstraint("id", name="pk_enrolments"),
        sa.UniqueConstraint("tenant_id", "id", name="uq_enrolments_tenant_id_id"),
        sa.UniqueConstraint("exam_id", "user_id", name="uq_enrolments_exam_id_user_id"),
        _fk("enrolments", ["exam_id"], "exams", ["id"], "CASCADE"),
        _fk(
            "enrolments",
            ["exam_id", "paper_set_id"],
            "exam_paper_sets",
            ["exam_id", "paper_set_id"],
            "RESTRICT",
        ),
        schema=S,
    )
    op.create_index("ix_enrolments_user_id", "enrolments", ["user_id"], schema=S)

    op.create_table(
        "sessions",
        _uuid("id"),
        _uuid("tenant_id"),
        _uuid("exam_id"),
        _uuid("enrolment_id"),
        _uuid("user_id"),
        _uuid("paper_set_id"),
        sa.Column("status", sa.Text(), nullable=False, server_default="active"),
        _ts("started_at"),
        _ts("server_deadline", default=False),
        _ts("close_at", default=False),
        _ts("submitted_at", nullable=True),
        sa.Column("submit_reason", sa.Text(), nullable=True),
        _uuid("device_id"),
        _uuid("pending_device_id", nullable=True),
        sa.Column("offline_ms", sa.BigInteger(), nullable=False, server_default=sa.text("0")),
        sa.Column("needs_review", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column(
            "review_reasons",
            pg.ARRAY(sa.Text()),
            nullable=False,
            server_default=sa.text("'{}'::text[]"),
        ),
        _ts("last_seen_at"),
        sa.PrimaryKeyConstraint("id", name="pk_sessions"),
        sa.UniqueConstraint("tenant_id", "id", name="uq_sessions_tenant_id_id"),
        sa.UniqueConstraint("enrolment_id", name="uq_sessions_enrolment_id"),
        _fk("sessions", ["enrolment_id"], "enrolments", ["id"], "CASCADE"),
        sa.CheckConstraint("status IN ('active', 'submitted')", name="ck_sessions_status"),
        sa.CheckConstraint(
            "submit_reason IN ('candidate', 'timeout', 'late')", name="ck_sessions_submit_reason"
        ),
        schema=S,
    )
    op.create_index("ix_sessions_exam_id", "sessions", ["exam_id"], schema=S)
    op.create_index(
        "ix_sessions_active_close_at",
        "sessions",
        ["close_at"],
        schema=S,
        postgresql_where=sa.text("status = 'active'"),
    )

    op.create_table(
        "responses",
        _uuid("tenant_id"),
        _uuid("session_id"),
        _uuid("question_id"),
        sa.Column("selected", pg.ARRAY(sa.Text()), nullable=False),
        sa.Column("client_seq", sa.BigInteger(), nullable=False),
        _ts("client_ts", default=False),
        _ts("received_at"),
        sa.PrimaryKeyConstraint("session_id", "question_id", name="pk_responses"),
        _fk("responses", ["session_id"], "sessions", ["id"], "CASCADE"),
        schema=S,
    )

    op.create_table(
        "session_events",
        _uuid("id"),
        _uuid("tenant_id"),
        _uuid("session_id"),
        _uuid("client_event_id"),
        sa.Column("type", sa.Text(), nullable=False),
        _ts("client_ts", default=False),
        sa.Column("duration_ms", sa.BigInteger(), nullable=True),
        _ts("received_at"),
        sa.PrimaryKeyConstraint("id", name="pk_session_events"),
        sa.UniqueConstraint(
            "session_id", "client_event_id", name="uq_session_events_session_id_client_event_id"
        ),
        _fk("session_events", ["session_id"], "sessions", ["id"], "CASCADE"),
        sa.CheckConstraint(
            "type IN (" + ", ".join(f"'{t}'" for t in EVENT_TYPES) + ")",
            name="ck_session_events_type",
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

    # The deadline sweeper finds expired sessions across tenants through this one function.
    # It runs as the owner, whose policy here only allows reading sessions.
    op.execute(
        f"CREATE POLICY sweep_expired ON {S}.sessions FOR SELECT TO CURRENT_USER USING (true)"
    )
    op.execute(f"""
        CREATE FUNCTION {S}.expired_sessions(p_now timestamptz, p_limit integer)
        RETURNS TABLE (tenant_id uuid, id uuid)
        LANGUAGE sql STABLE SECURITY DEFINER
        SET search_path = pg_catalog, pg_temp
        AS $$
            SELECT s.tenant_id, s.id FROM {S}.sessions s
            WHERE s.status = 'active' AND s.close_at < p_now
            ORDER BY s.close_at
            LIMIT least(greatest(p_limit, 1), 1000)
        $$
        """)
    op.execute(f"REVOKE ALL ON FUNCTION {S}.expired_sessions(timestamptz, integer) FROM PUBLIC")
    op.execute(f"GRANT EXECUTE ON FUNCTION {S}.expired_sessions(timestamptz, integer) TO {role}")

    op.execute(f"GRANT USAGE ON SCHEMA {S} TO {role}")
    for table, privileges in GRANTS.items():
        op.execute(f"GRANT {privileges} ON {S}.{table} TO {role}")


def downgrade() -> None:
    role = app_role()
    for table, privileges in GRANTS.items():
        op.execute(f"REVOKE {privileges} ON {S}.{table} FROM {role}")
    op.execute(f"REVOKE USAGE ON SCHEMA {S} FROM {role}")
    op.execute(f"DROP FUNCTION {S}.expired_sessions(timestamptz, integer)")
    op.execute(f"DROP POLICY sweep_expired ON {S}.sessions")
    for stmt in drop_relay_ddl(S):
        op.execute(stmt)
    for table in TABLES:
        for stmt in disable_tenant_rls(S, table):
            op.execute(stmt)
    for table in reversed(TABLES):
        op.drop_table(table, schema=S)
