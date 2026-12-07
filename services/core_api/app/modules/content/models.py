"""ORM models for the `content` schema: question bank, papers, published paper sets and keys.

Answer keys live in `answer_keys` (the live key an author edits) and are snapshotted into
`paper_set_items.correct_keys` at publish time, so scoring always uses the key the paper was
published with. Neither ever leaves the server except on internal routes.
"""

from datetime import datetime
from decimal import Decimal
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKeyConstraint,
    Index,
    Integer,
    LargeBinary,
    MetaData,
    Numeric,
    SmallInteger,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import ARRAY, JSONB
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

from oas_common.audit import audit_table
from oas_common.outbox import outbox_table

SCHEMA = "content"

metadata = MetaData(
    schema=SCHEMA,
    naming_convention={
        "ix": "ix_%(table_name)s_%(column_0_N_name)s",
        "uq": "uq_%(table_name)s_%(column_0_N_name)s",
        "ck": "ck_%(table_name)s_%(constraint_name)s",
        "fk": "fk_%(table_name)s_%(column_0_N_name)s_%(referred_table_name)s",
        "pk": "pk_%(table_name)s",
    },
)


class Base(DeclarativeBase):
    metadata = metadata


def _now() -> Mapped[datetime]:
    return mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())


def _tenant_fk(cols: list[str], table: str, ref: list[str], ondelete: str) -> ForeignKeyConstraint:
    return ForeignKeyConstraint(
        ["tenant_id", *cols],
        [f"{table}.tenant_id", *(f"{table}.{c}" for c in ref)],
        ondelete=ondelete,
    )


class Subject(Base):
    __tablename__ = "subjects"
    __table_args__ = (UniqueConstraint("tenant_id", "id"), UniqueConstraint("tenant_id", "name"))

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    tenant_id: Mapped[UUID] = mapped_column()
    name: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = _now()


class Question(Base):
    __tablename__ = "questions"
    __table_args__ = (
        UniqueConstraint("tenant_id", "id"),
        _tenant_fk(["subject_id"], "subjects", ["id"], "RESTRICT"),
        CheckConstraint("type IN ('single', 'multiple')", name="type"),
        CheckConstraint("locale IN ('en', 'or')", name="locale"),
        CheckConstraint("status IN ('draft', 'in_review', 'approved')", name="status"),
        CheckConstraint("difficulty BETWEEN 1 AND 5", name="difficulty"),
        Index("ix_questions_tenant_id_status", "tenant_id", "status"),
    )

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    tenant_id: Mapped[UUID] = mapped_column()
    subject_id: Mapped[UUID | None] = mapped_column()
    type: Mapped[str] = mapped_column(Text)
    body_json: Mapped[dict[str, Any]] = mapped_column(JSONB)
    locale: Mapped[str] = mapped_column(Text)
    difficulty: Mapped[int | None] = mapped_column(SmallInteger)
    tags: Mapped[list[str]] = mapped_column(ARRAY(Text), server_default=text("'{}'::text[]"))
    status: Mapped[str] = mapped_column(Text, server_default="draft")
    review_note: Mapped[str | None] = mapped_column(Text)
    version: Mapped[int] = mapped_column(Integer, server_default=text("1"))
    created_by: Mapped[UUID] = mapped_column()
    created_at: Mapped[datetime] = _now()
    updated_at: Mapped[datetime] = _now()


class Option(Base):
    __tablename__ = "options"
    __table_args__ = (
        _tenant_fk(["question_id"], "questions", ["id"], "CASCADE"),
        CheckConstraint("option_key ~ '^[A-H]$'", name="option_key"),
    )

    tenant_id: Mapped[UUID] = mapped_column()
    question_id: Mapped[UUID] = mapped_column(primary_key=True)
    option_key: Mapped[str] = mapped_column(Text, primary_key=True)
    position: Mapped[int] = mapped_column(SmallInteger)
    body_json: Mapped[dict[str, Any]] = mapped_column(JSONB)


class AnswerKey(Base):
    __tablename__ = "answer_keys"
    __table_args__ = (
        _tenant_fk(["question_id"], "questions", ["id"], "CASCADE"),
        CheckConstraint("cardinality(correct_keys) >= 1", name="not_empty"),
    )

    tenant_id: Mapped[UUID] = mapped_column()
    question_id: Mapped[UUID] = mapped_column(primary_key=True)
    correct_keys: Mapped[list[str]] = mapped_column(ARRAY(Text))
    updated_at: Mapped[datetime] = _now()


class Media(Base):
    __tablename__ = "media"
    __table_args__ = (
        UniqueConstraint("tenant_id", "id"),
        CheckConstraint(
            "content_type IN ('image/png', 'image/jpeg', 'image/webp', 'image/gif')",
            name="content_type",
        ),
    )

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    tenant_id: Mapped[UUID] = mapped_column()
    content_type: Mapped[str] = mapped_column(Text)
    byte_size: Mapped[int] = mapped_column(Integer)
    sha256: Mapped[str] = mapped_column(Text)
    storage_key: Mapped[str] = mapped_column(Text)
    created_by: Mapped[UUID] = mapped_column()
    created_at: Mapped[datetime] = _now()


class Paper(Base):
    __tablename__ = "papers"
    __table_args__ = (
        UniqueConstraint("tenant_id", "id"),
        CheckConstraint("status IN ('draft', 'published')", name="status"),
    )

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    tenant_id: Mapped[UUID] = mapped_column()
    title: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(Text, server_default="draft")
    created_by: Mapped[UUID] = mapped_column()
    created_at: Mapped[datetime] = _now()
    updated_at: Mapped[datetime] = _now()
    published_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class PaperSection(Base):
    __tablename__ = "paper_sections"
    __table_args__ = (
        UniqueConstraint("tenant_id", "id"),
        _tenant_fk(["paper_id"], "papers", ["id"], "CASCADE"),
        CheckConstraint("marks_correct > 0", name="marks_correct"),
        CheckConstraint("marks_wrong >= 0", name="marks_wrong"),
        Index("ix_paper_sections_paper_id", "paper_id"),
    )

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    tenant_id: Mapped[UUID] = mapped_column()
    paper_id: Mapped[UUID] = mapped_column()
    position: Mapped[int] = mapped_column(SmallInteger)
    title: Mapped[str] = mapped_column(Text)
    # Marks for a correct answer, and the penalty subtracted for a wrong one (0 = none).
    marks_correct: Mapped[Decimal] = mapped_column(Numeric(6, 2))
    marks_wrong: Mapped[Decimal] = mapped_column(Numeric(6, 2), server_default=text("0"))
    shuffle_questions: Mapped[bool] = mapped_column(Boolean, server_default=text("false"))
    shuffle_options: Mapped[bool] = mapped_column(Boolean, server_default=text("false"))


class PaperSectionQuestion(Base):
    __tablename__ = "paper_section_questions"
    __table_args__ = (
        _tenant_fk(["section_id"], "paper_sections", ["id"], "CASCADE"),
        _tenant_fk(["question_id"], "questions", ["id"], "RESTRICT"),
    )

    tenant_id: Mapped[UUID] = mapped_column()
    section_id: Mapped[UUID] = mapped_column(primary_key=True)
    question_id: Mapped[UUID] = mapped_column(primary_key=True)
    position: Mapped[int] = mapped_column(SmallInteger)


class PaperSet(Base):
    __tablename__ = "paper_sets"
    __table_args__ = (
        UniqueConstraint("tenant_id", "id"),
        UniqueConstraint("paper_id", "label"),
        _tenant_fk(["paper_id"], "papers", ["id"], "RESTRICT"),
    )

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    tenant_id: Mapped[UUID] = mapped_column()
    paper_id: Mapped[UUID] = mapped_column()
    label: Mapped[str] = mapped_column(Text)
    bundle_path: Mapped[str] = mapped_column(Text)
    bundle_sha256: Mapped[str] = mapped_column(Text)
    bundle_bytes: Mapped[int] = mapped_column(Integer)
    # AES-GCM bundle key, wrapped under the deployment KEK. exam-api unwraps it at start.
    wrapped_key: Mapped[bytes] = mapped_column(LargeBinary)
    created_at: Mapped[datetime] = _now()


class PaperSetItem(Base):
    __tablename__ = "paper_set_items"
    __table_args__ = (
        _tenant_fk(["paper_set_id"], "paper_sets", ["id"], "CASCADE"),
        _tenant_fk(["question_id"], "questions", ["id"], "RESTRICT"),
        _tenant_fk(["section_id"], "paper_sections", ["id"], "RESTRICT"),
        CheckConstraint("question_type IN ('single', 'multiple')", name="question_type"),
    )

    tenant_id: Mapped[UUID] = mapped_column()
    paper_set_id: Mapped[UUID] = mapped_column(primary_key=True)
    question_id: Mapped[UUID] = mapped_column(primary_key=True)
    section_id: Mapped[UUID] = mapped_column()
    position: Mapped[int] = mapped_column(SmallInteger)
    question_type: Mapped[str] = mapped_column(Text)
    option_order: Mapped[list[str]] = mapped_column(ARRAY(Text))
    # Snapshot of the answer key at publish time; used for scoring.
    correct_keys: Mapped[list[str]] = mapped_column(ARRAY(Text))


audit_log = audit_table(metadata)
outbox = outbox_table(metadata)
