"""identity: candidate roll numbers (email optional) and the outbox relay functions

Revision ID: 0002
Revises: 0001
Create Date: 2026-12-06

Touches only the identity schema. Must be reversible.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

from oas_common.migrations import app_role
from oas_common.outbox import drop_relay_ddl, relay_ddl

revision: str = "0002"
down_revision: str | None = "0001"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

S = "identity"


def upgrade() -> None:
    op.add_column("users", sa.Column("roll_number", sa.Text(), nullable=True), schema=S)
    op.alter_column("users", "email", existing_type=sa.Text(), nullable=True, schema=S)
    op.create_unique_constraint(
        "uq_users_tenant_id_roll_number", "users", ["tenant_id", "roll_number"], schema=S
    )
    op.create_check_constraint(
        op.f("ck_users_login_present"),
        "users",
        "email IS NOT NULL OR roll_number IS NOT NULL",
        schema=S,
    )
    op.create_check_constraint(
        op.f("ck_users_roll_number_format"),
        "users",
        "roll_number ~ '^[A-Z0-9][A-Z0-9/_.-]{0,31}$'",
        schema=S,
    )
    for stmt in relay_ddl(S, app_role()):
        op.execute(stmt)


def downgrade() -> None:
    for stmt in drop_relay_ddl(S):
        op.execute(stmt)
    # Roll-number-only accounts get a placeholder address so email can be NOT NULL again.
    op.execute(
        f"UPDATE {S}.users SET email = lower(roll_number) || '@roll-number.invalid' "
        "WHERE email IS NULL"
    )
    op.drop_constraint("ck_users_roll_number_format", "users", schema=S)
    op.drop_constraint("ck_users_login_present", "users", schema=S)
    op.drop_constraint("uq_users_tenant_id_roll_number", "users", schema=S)
    op.alter_column("users", "email", existing_type=sa.Text(), nullable=False, schema=S)
    op.drop_column("users", "roll_number", schema=S)
