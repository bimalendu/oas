"""content: subjects, questions, options, answer keys, media, papers, paper sets, audit, outbox

Revision ID: 0001
Revises:
Create Date: 2026-12-06

Touches only the content schema. Must be reversible.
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

S = "content"

TABLES = (
    "subjects",
    "questions",
    "options",
    "answer_keys",
    "media",
    "papers",
    "paper_sections",
    "paper_section_questions",
    "paper_sets",
    "paper_set_items",
    "audit_log",
    "outbox",
)

GRANTS = {
    "subjects": "SELECT, INSERT, UPDATE, DELETE",
    "questions": "SELECT, INSERT, UPDATE, DELETE",
    "options": "SELECT, INSERT, UPDATE, DELETE",
    "answer_keys": "SELECT, INSERT, UPDATE, DELETE",
    "media": "SELECT, INSERT",
    "papers": "SELECT, INSERT, UPDATE, DELETE",
    "paper_sections": "SELECT, INSERT, UPDATE, DELETE",
    "paper_section_questions": "SELECT, INSERT, UPDATE, DELETE",
    # Published sets are immutable.
    "paper_sets": "SELECT, INSERT",
    "paper_set_items": "SELECT, INSERT",
    "audit_log": "SELECT, INSERT",
    "outbox": "SELECT, INSERT",
}


def _uuid(name: str, nullable: bool = False) -> sa.Column:
    return sa.Column(name, pg.UUID(as_uuid=True), nullable=nullable)


def _ts(name: str, nullable: bool = False) -> sa.Column:
    default = None if nullable else sa.func.now()
    return sa.Column(name, sa.DateTime(timezone=True), nullable=nullable, server_default=default)


def _fk(
    table: str, cols: list[str], ref: str, ref_cols: list[str], ondelete: str
) -> sa.ForeignKeyConstraint:
    return sa.ForeignKeyConstraint(
        ["tenant_id", *cols],
        [f"{S}.{ref}.tenant_id", *(f"{S}.{ref}.{c}" for c in ref_cols)],
        name=f"fk_{table}_tenant_id_{'_'.join(cols)}_{ref}",
        ondelete=ondelete,
    )


def _text_array(name: str, default: bool = False) -> sa.Column:
    return sa.Column(
        name,
        pg.ARRAY(sa.Text()),
        nullable=False,
        server_default=sa.text("'{}'::text[]") if default else None,
    )


def upgrade() -> None:
    role = app_role()

    op.create_table(
        "subjects",
        _uuid("id"),
        _uuid("tenant_id"),
        sa.Column("name", sa.Text(), nullable=False),
        _ts("created_at"),
        sa.PrimaryKeyConstraint("id", name="pk_subjects"),
        sa.UniqueConstraint("tenant_id", "id", name="uq_subjects_tenant_id_id"),
        sa.UniqueConstraint("tenant_id", "name", name="uq_subjects_tenant_id_name"),
        schema=S,
    )

    op.create_table(
        "questions",
        _uuid("id"),
        _uuid("tenant_id"),
        _uuid("subject_id", nullable=True),
        sa.Column("type", sa.Text(), nullable=False),
        sa.Column("body_json", pg.JSONB(), nullable=False),
        sa.Column("locale", sa.Text(), nullable=False),
        sa.Column("difficulty", sa.SmallInteger(), nullable=True),
        _text_array("tags", default=True),
        sa.Column("status", sa.Text(), nullable=False, server_default="draft"),
        sa.Column("review_note", sa.Text(), nullable=True),
        sa.Column("version", sa.Integer(), nullable=False, server_default=sa.text("1")),
        _uuid("created_by"),
        _ts("created_at"),
        _ts("updated_at"),
        sa.PrimaryKeyConstraint("id", name="pk_questions"),
        sa.UniqueConstraint("tenant_id", "id", name="uq_questions_tenant_id_id"),
        _fk("questions", ["subject_id"], "subjects", ["id"], "RESTRICT"),
        sa.CheckConstraint("type IN ('single', 'multiple')", name="ck_questions_type"),
        sa.CheckConstraint("locale IN ('en', 'or')", name="ck_questions_locale"),
        sa.CheckConstraint(
            "status IN ('draft', 'in_review', 'approved')", name="ck_questions_status"
        ),
        sa.CheckConstraint("difficulty BETWEEN 1 AND 5", name="ck_questions_difficulty"),
        schema=S,
    )
    op.create_index("ix_questions_tenant_id_status", "questions", ["tenant_id", "status"], schema=S)

    op.create_table(
        "options",
        _uuid("tenant_id"),
        _uuid("question_id"),
        sa.Column("option_key", sa.Text(), nullable=False),
        sa.Column("position", sa.SmallInteger(), nullable=False),
        sa.Column("body_json", pg.JSONB(), nullable=False),
        sa.PrimaryKeyConstraint("question_id", "option_key", name="pk_options"),
        _fk("options", ["question_id"], "questions", ["id"], "CASCADE"),
        sa.CheckConstraint("option_key ~ '^[A-H]$'", name="ck_options_option_key"),
        schema=S,
    )

    op.create_table(
        "answer_keys",
        _uuid("tenant_id"),
        _uuid("question_id"),
        _text_array("correct_keys"),
        _ts("updated_at"),
        sa.PrimaryKeyConstraint("question_id", name="pk_answer_keys"),
        _fk("answer_keys", ["question_id"], "questions", ["id"], "CASCADE"),
        sa.CheckConstraint("cardinality(correct_keys) >= 1", name="ck_answer_keys_not_empty"),
        schema=S,
    )

    op.create_table(
        "media",
        _uuid("id"),
        _uuid("tenant_id"),
        sa.Column("content_type", sa.Text(), nullable=False),
        sa.Column("byte_size", sa.Integer(), nullable=False),
        sa.Column("sha256", sa.Text(), nullable=False),
        sa.Column("storage_key", sa.Text(), nullable=False),
        _uuid("created_by"),
        _ts("created_at"),
        sa.PrimaryKeyConstraint("id", name="pk_media"),
        sa.UniqueConstraint("tenant_id", "id", name="uq_media_tenant_id_id"),
        sa.CheckConstraint(
            "content_type IN ('image/png', 'image/jpeg', 'image/webp', 'image/gif')",
            name="ck_media_content_type",
        ),
        schema=S,
    )

    op.create_table(
        "papers",
        _uuid("id"),
        _uuid("tenant_id"),
        sa.Column("title", sa.Text(), nullable=False),
        sa.Column("status", sa.Text(), nullable=False, server_default="draft"),
        _uuid("created_by"),
        _ts("created_at"),
        _ts("updated_at"),
        _ts("published_at", nullable=True),
        sa.PrimaryKeyConstraint("id", name="pk_papers"),
        sa.UniqueConstraint("tenant_id", "id", name="uq_papers_tenant_id_id"),
        sa.CheckConstraint("status IN ('draft', 'published')", name="ck_papers_status"),
        schema=S,
    )

    op.create_table(
        "paper_sections",
        _uuid("id"),
        _uuid("tenant_id"),
        _uuid("paper_id"),
        sa.Column("position", sa.SmallInteger(), nullable=False),
        sa.Column("title", sa.Text(), nullable=False),
        sa.Column("marks_correct", sa.Numeric(6, 2), nullable=False),
        sa.Column("marks_wrong", sa.Numeric(6, 2), nullable=False, server_default=sa.text("0")),
        sa.Column(
            "shuffle_questions", sa.Boolean(), nullable=False, server_default=sa.text("false")
        ),
        sa.Column("shuffle_options", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.PrimaryKeyConstraint("id", name="pk_paper_sections"),
        sa.UniqueConstraint("tenant_id", "id", name="uq_paper_sections_tenant_id_id"),
        _fk("paper_sections", ["paper_id"], "papers", ["id"], "CASCADE"),
        sa.CheckConstraint("marks_correct > 0", name="ck_paper_sections_marks_correct"),
        sa.CheckConstraint("marks_wrong >= 0", name="ck_paper_sections_marks_wrong"),
        schema=S,
    )
    op.create_index("ix_paper_sections_paper_id", "paper_sections", ["paper_id"], schema=S)

    op.create_table(
        "paper_section_questions",
        _uuid("tenant_id"),
        _uuid("section_id"),
        _uuid("question_id"),
        sa.Column("position", sa.SmallInteger(), nullable=False),
        sa.PrimaryKeyConstraint("section_id", "question_id", name="pk_paper_section_questions"),
        _fk("paper_section_questions", ["section_id"], "paper_sections", ["id"], "CASCADE"),
        _fk("paper_section_questions", ["question_id"], "questions", ["id"], "RESTRICT"),
        schema=S,
    )

    op.create_table(
        "paper_sets",
        _uuid("id"),
        _uuid("tenant_id"),
        _uuid("paper_id"),
        sa.Column("label", sa.Text(), nullable=False),
        sa.Column("bundle_path", sa.Text(), nullable=False),
        sa.Column("bundle_sha256", sa.Text(), nullable=False),
        sa.Column("bundle_bytes", sa.Integer(), nullable=False),
        sa.Column("wrapped_key", sa.LargeBinary(), nullable=False),
        _ts("created_at"),
        sa.PrimaryKeyConstraint("id", name="pk_paper_sets"),
        sa.UniqueConstraint("tenant_id", "id", name="uq_paper_sets_tenant_id_id"),
        sa.UniqueConstraint("paper_id", "label", name="uq_paper_sets_paper_id_label"),
        _fk("paper_sets", ["paper_id"], "papers", ["id"], "RESTRICT"),
        schema=S,
    )

    op.create_table(
        "paper_set_items",
        _uuid("tenant_id"),
        _uuid("paper_set_id"),
        _uuid("question_id"),
        _uuid("section_id"),
        sa.Column("position", sa.SmallInteger(), nullable=False),
        sa.Column("question_type", sa.Text(), nullable=False),
        _text_array("option_order"),
        _text_array("correct_keys"),
        sa.PrimaryKeyConstraint("paper_set_id", "question_id", name="pk_paper_set_items"),
        _fk("paper_set_items", ["paper_set_id"], "paper_sets", ["id"], "CASCADE"),
        _fk("paper_set_items", ["question_id"], "questions", ["id"], "RESTRICT"),
        _fk("paper_set_items", ["section_id"], "paper_sections", ["id"], "RESTRICT"),
        sa.CheckConstraint(
            "question_type IN ('single', 'multiple')", name="ck_paper_set_items_question_type"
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
