"""identity: tenants, users, roles, consents, refresh tokens, audit log, outbox

Revision ID: 0001
Revises:
Create Date: 2026-12-05

Touches only the identity schema. Must be reversible.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql as pg

from oas_common.migrations import app_role
from oas_common.rls import disable_tenant_rls, enable_tenant_rls

revision: str = "0001"
down_revision: str | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

S = "identity"

# Tables carrying tenant_id, all under FORCE ROW LEVEL SECURITY.
TENANT_OWNED = ("users", "user_roles", "consents", "refresh_tokens", "audit_log", "outbox")

GRANTS = {
    "tenants": "SELECT, INSERT, UPDATE",
    "users": "SELECT, INSERT, UPDATE, DELETE",
    "roles": "SELECT",
    "user_roles": "SELECT, INSERT, DELETE",
    "consents": "SELECT, INSERT, UPDATE",
    "refresh_tokens": "SELECT, INSERT, UPDATE, DELETE",
    "audit_log": "SELECT, INSERT",
    "outbox": "SELECT, INSERT",
}

ROLES = [
    ("admin", "Manages the organisation, its users and settings"),
    ("author", "Writes questions and builds papers"),
    ("reviewer", "Reviews questions and answer keys"),
    ("candidate", "Sits exams"),
]


def _uuid(name: str, **kw: object) -> sa.Column:
    return sa.Column(name, pg.UUID(as_uuid=True), **kw)


def _ts(name: str, *, nullable: bool = False, default_now: bool = True) -> sa.Column:
    """timestamptz; NOT NULL columns default to now() unless default_now=False."""
    default = sa.func.now() if default_now and not nullable else None
    return sa.Column(name, sa.DateTime(timezone=True), nullable=nullable, server_default=default)


def _tenant_user_fk(table: str) -> sa.ForeignKeyConstraint:
    return sa.ForeignKeyConstraint(
        ["tenant_id", "user_id"],
        [f"{S}.users.tenant_id", f"{S}.users.id"],
        name=f"fk_{table}_tenant_id_user_id_users",
        ondelete="CASCADE",
    )


def upgrade() -> None:
    role = app_role()

    op.create_table(
        "tenants",
        _uuid("id", nullable=False),
        sa.Column("slug", sa.Text(), nullable=False),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column("fiduciary_role", sa.Text(), nullable=False),
        sa.Column("status", sa.Text(), nullable=False, server_default="active"),
        _ts("created_at"),
        sa.PrimaryKeyConstraint("id", name="pk_tenants"),
        sa.UniqueConstraint("slug", name="uq_tenants_slug"),
        sa.CheckConstraint(
            "fiduciary_role IN ('institution', 'forkics')", name="ck_tenants_fiduciary_role"
        ),
        sa.CheckConstraint("status IN ('active', 'suspended')", name="ck_tenants_status"),
        sa.CheckConstraint("slug ~ '^[a-z0-9][a-z0-9-]{1,62}$'", name="ck_tenants_slug_format"),
        schema=S,
    )

    op.create_table(
        "users",
        _uuid("id", nullable=False),
        _uuid("tenant_id", nullable=False),
        sa.Column("email", sa.Text(), nullable=False),
        sa.Column("full_name", sa.Text(), nullable=False),
        sa.Column("password_hash", sa.Text(), nullable=True),
        sa.Column("status", sa.Text(), nullable=False, server_default="active"),
        _ts("created_at"),
        _ts("updated_at"),
        sa.PrimaryKeyConstraint("id", name="pk_users"),
        sa.ForeignKeyConstraint(
            ["tenant_id"],
            [f"{S}.tenants.id"],
            name="fk_users_tenant_id_tenants",
            ondelete="CASCADE",
        ),
        sa.UniqueConstraint("tenant_id", "id", name="uq_users_tenant_id_id"),
        sa.UniqueConstraint("tenant_id", "email", name="uq_users_tenant_id_email"),
        sa.CheckConstraint("status IN ('active', 'disabled')", name="ck_users_status"),
        sa.CheckConstraint("email = lower(email)", name="ck_users_email_lowercase"),
        schema=S,
    )

    roles = op.create_table(
        "roles",
        sa.Column("code", sa.Text(), nullable=False),
        sa.Column("description", sa.Text(), nullable=False),
        sa.PrimaryKeyConstraint("code", name="pk_roles"),
        schema=S,
    )
    op.bulk_insert(roles, [{"code": c, "description": d} for c, d in ROLES])

    op.create_table(
        "user_roles",
        _uuid("tenant_id", nullable=False),
        _uuid("user_id", nullable=False),
        sa.Column("role_code", sa.Text(), nullable=False),
        _ts("granted_at"),
        sa.PrimaryKeyConstraint("user_id", "role_code", name="pk_user_roles"),
        _tenant_user_fk("user_roles"),
        sa.ForeignKeyConstraint(
            ["role_code"], [f"{S}.roles.code"], name="fk_user_roles_role_code_roles"
        ),
        schema=S,
    )

    op.create_table(
        "consents",
        _uuid("id", nullable=False),
        _uuid("tenant_id", nullable=False),
        _uuid("user_id", nullable=False),
        sa.Column("purpose", sa.Text(), nullable=False),
        sa.Column("version", sa.Text(), nullable=False),
        _ts("granted_at"),
        _ts("revoked_at", nullable=True),
        sa.PrimaryKeyConstraint("id", name="pk_consents"),
        _tenant_user_fk("consents"),
        sa.CheckConstraint(
            "purpose IN ('results_storage', 'results_email', "
            "'proctoring_camera', 'proctoring_microphone')",
            name="ck_consents_purpose",
        ),
        schema=S,
    )
    op.create_index(
        "uq_consents_active_purpose",
        "consents",
        ["user_id", "purpose"],
        unique=True,
        schema=S,
        postgresql_where=sa.text("revoked_at IS NULL"),
    )

    op.create_table(
        "refresh_tokens",
        _uuid("id", nullable=False),
        _uuid("tenant_id", nullable=False),
        _uuid("user_id", nullable=False),
        _uuid("family_id", nullable=False),
        sa.Column("token_hash", sa.LargeBinary(), nullable=False),
        _ts("created_at"),
        _ts("expires_at", default_now=False),
        _ts("rotated_at", nullable=True),
        _ts("revoked_at", nullable=True),
        sa.PrimaryKeyConstraint("id", name="pk_refresh_tokens"),
        sa.UniqueConstraint("token_hash", name="uq_refresh_tokens_token_hash"),
        _tenant_user_fk("refresh_tokens"),
        schema=S,
    )
    op.create_index("ix_refresh_tokens_family_id", "refresh_tokens", ["family_id"], schema=S)

    op.create_table(
        "audit_log",
        _uuid("id", nullable=False),
        _uuid("tenant_id", nullable=False),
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
        "ix_audit_log_tenant_id_occurred_at",
        "audit_log",
        ["tenant_id", "occurred_at"],
        schema=S,
    )

    op.create_table(
        "outbox",
        _uuid("id", nullable=False),
        _uuid("tenant_id", nullable=False),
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

    # Row-Level Security. tenants is keyed by its own id and is not FORCEd, so that the
    # SECURITY DEFINER slug lookup below (running as the owner) can resolve a tenant
    # before a request has one. The app role is never the owner, so RLS always applies to it.
    for stmt in enable_tenant_rls(S, "tenants", column="id", force=False):
        op.execute(stmt)
    for table in TENANT_OWNED:
        for stmt in enable_tenant_rls(S, table):
            op.execute(stmt)

    op.execute(f"""
        CREATE FUNCTION {S}.tenant_id_for_slug(p_slug text) RETURNS uuid
        LANGUAGE sql STABLE SECURITY DEFINER
        SET search_path = pg_catalog, pg_temp
        AS $$ SELECT id FROM {S}.tenants WHERE slug = p_slug AND status = 'active' $$
        """)
    op.execute(f"REVOKE ALL ON FUNCTION {S}.tenant_id_for_slug(text) FROM PUBLIC")
    op.execute(f"GRANT EXECUTE ON FUNCTION {S}.tenant_id_for_slug(text) TO {role}")

    op.execute(f"GRANT USAGE ON SCHEMA {S} TO {role}")
    for table, privileges in GRANTS.items():
        op.execute(f"GRANT {privileges} ON {S}.{table} TO {role}")


def downgrade() -> None:
    role = app_role()
    for table, privileges in GRANTS.items():
        op.execute(f"REVOKE {privileges} ON {S}.{table} FROM {role}")
    op.execute(f"REVOKE USAGE ON SCHEMA {S} FROM {role}")
    op.execute(f"DROP FUNCTION {S}.tenant_id_for_slug(text)")

    for table in TENANT_OWNED:
        for stmt in disable_tenant_rls(S, table):
            op.execute(stmt)
    for stmt in disable_tenant_rls(S, "tenants"):
        op.execute(stmt)

    op.drop_index("ix_outbox_unpublished", table_name="outbox", schema=S)
    op.drop_table("outbox", schema=S)
    op.drop_index("ix_audit_log_tenant_id_occurred_at", table_name="audit_log", schema=S)
    op.drop_table("audit_log", schema=S)
    op.drop_index("ix_refresh_tokens_family_id", table_name="refresh_tokens", schema=S)
    op.drop_table("refresh_tokens", schema=S)
    op.drop_index("uq_consents_active_purpose", table_name="consents", schema=S)
    op.drop_table("consents", schema=S)
    op.drop_table("user_roles", schema=S)
    op.drop_table("roles", schema=S)
    op.drop_table("users", schema=S)
    op.drop_table("tenants", schema=S)
