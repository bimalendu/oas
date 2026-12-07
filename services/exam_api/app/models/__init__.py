"""ORM models for the `exam` schema: exams, enrolments, sessions, responses, session events.

exam-api keeps its own copy of what it needs from a published paper (sets, bundle locations,
wrapped keys, valid option keys) in `exam_paper_sets`, fetched from core-api when the exam is
created. It never holds answer keys.
"""

from datetime import datetime
from decimal import Decimal
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKeyConstraint,
    Index,
    Integer,
    LargeBinary,
    MetaData,
    Numeric,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import ARRAY, JSONB
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

from oas_common.audit import audit_table
from oas_common.outbox import outbox_table

SCHEMA = "exam"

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

INTEGRITY_EVENTS = ("visibility_hidden", "visibility_visible", "window_blur", "fullscreen_exit")
SYSTEM_EVENTS = ("offline", "device_switch", "device_switch_requested", "late_sync")
EVENT_TYPES = INTEGRITY_EVENTS + SYSTEM_EVENTS


class Base(DeclarativeBase):
    metadata = metadata


def _ts(nullable: bool = False) -> Any:
    return mapped_column(
        DateTime(timezone=True),
        nullable=nullable,
        server_default=None if nullable else func.now(),
    )


def _tenant_fk(cols: list[str], table: str, ref: list[str], ondelete: str) -> ForeignKeyConstraint:
    return ForeignKeyConstraint(
        ["tenant_id", *cols],
        [f"{table}.tenant_id", *(f"{table}.{c}" for c in ref)],
        ondelete=ondelete,
    )


class Exam(Base):
    __tablename__ = "exams"
    __table_args__ = (
        UniqueConstraint("tenant_id", "id"),
        CheckConstraint("window_end > window_start", name="window"),
        CheckConstraint("duration_seconds > 0", name="duration"),
        CheckConstraint("offline_grace_seconds >= 0", name="offline_grace"),
        CheckConstraint("proctoring_level IN ('off')", name="proctoring_level"),
    )

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    tenant_id: Mapped[UUID] = mapped_column()
    title: Mapped[str] = mapped_column(Text)
    paper_id: Mapped[UUID] = mapped_column()
    window_start: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    window_end: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    duration_seconds: Mapped[int] = mapped_column(Integer)
    # Answers and submits are accepted until deadline + grace (offline candidates syncing).
    offline_grace_seconds: Mapped[int] = mapped_column(Integer, server_default=text("300"))
    # {offline_time_counts, integrity_log, device_switch_requires_approval, show_results}
    rules: Mapped[dict[str, Any]] = mapped_column(JSONB)
    # Phase 5 hook; only 'off' until proctoring is approved.
    proctoring_level: Mapped[str] = mapped_column(Text, server_default="off")
    total_marks: Mapped[Decimal] = mapped_column(Numeric(8, 2))
    created_by: Mapped[UUID] = mapped_column()
    created_at: Mapped[datetime] = _ts()


class ExamPaperSet(Base):
    __tablename__ = "exam_paper_sets"
    __table_args__ = (
        UniqueConstraint("tenant_id", "exam_id", "paper_set_id"),
        _tenant_fk(["exam_id"], "exams", ["id"], "CASCADE"),
    )

    tenant_id: Mapped[UUID] = mapped_column()
    exam_id: Mapped[UUID] = mapped_column(primary_key=True)
    paper_set_id: Mapped[UUID] = mapped_column(primary_key=True)
    label: Mapped[str] = mapped_column(Text)
    bundle_url: Mapped[str] = mapped_column(Text)
    bundle_sha256: Mapped[str] = mapped_column(Text)
    wrapped_key: Mapped[bytes] = mapped_column(LargeBinary)
    # [{question_id, section_id, type, option_keys}] for validating answers.
    items: Mapped[list[dict[str, Any]]] = mapped_column(JSONB)


class Enrolment(Base):
    __tablename__ = "enrolments"
    __table_args__ = (
        UniqueConstraint("tenant_id", "id"),
        UniqueConstraint("exam_id", "user_id"),
        _tenant_fk(["exam_id"], "exams", ["id"], "CASCADE"),
        _tenant_fk(
            ["exam_id", "paper_set_id"], "exam_paper_sets", ["exam_id", "paper_set_id"], "RESTRICT"
        ),
        Index("ix_enrolments_user_id", "user_id"),
    )

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    tenant_id: Mapped[UUID] = mapped_column()
    exam_id: Mapped[UUID] = mapped_column()
    user_id: Mapped[UUID] = mapped_column()
    paper_set_id: Mapped[UUID] = mapped_column()
    created_at: Mapped[datetime] = _ts()


class Session(Base):
    __tablename__ = "sessions"
    __table_args__ = (
        UniqueConstraint("tenant_id", "id"),
        UniqueConstraint("enrolment_id"),
        _tenant_fk(["enrolment_id"], "enrolments", ["id"], "CASCADE"),
        CheckConstraint("status IN ('active', 'submitted')", name="status"),
        CheckConstraint("submit_reason IN ('candidate', 'timeout', 'late')", name="submit_reason"),
        Index("ix_sessions_exam_id", "exam_id"),
        Index(
            "ix_sessions_active_close_at",
            "close_at",
            postgresql_where=text("status = 'active'"),
        ),
    )

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    tenant_id: Mapped[UUID] = mapped_column()
    exam_id: Mapped[UUID] = mapped_column()
    enrolment_id: Mapped[UUID] = mapped_column()
    user_id: Mapped[UUID] = mapped_column()
    paper_set_id: Mapped[UUID] = mapped_column()
    status: Mapped[str] = mapped_column(Text, server_default="active")
    started_at: Mapped[datetime] = _ts()
    # The server owns the deadline; clients only display it.
    server_deadline: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    # server_deadline + the exam's offline grace: the last moment anything is accepted.
    close_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    submitted_at: Mapped[datetime | None] = _ts(nullable=True)
    submit_reason: Mapped[str | None] = mapped_column(Text)
    device_id: Mapped[UUID] = mapped_column()
    pending_device_id: Mapped[UUID | None] = mapped_column()
    offline_ms: Mapped[int] = mapped_column(BigInteger, server_default=text("0"))
    needs_review: Mapped[bool] = mapped_column(Boolean, server_default=text("false"))
    review_reasons: Mapped[list[str]] = mapped_column(
        ARRAY(Text), server_default=text("'{}'::text[]")
    )
    last_seen_at: Mapped[datetime] = _ts()


class Response(Base):
    """One row per (session, question). An upsert applies only when the incoming client_seq
    is greater than the stored one, so retries, duplicates and reordering are harmless."""

    __tablename__ = "responses"
    __table_args__ = (_tenant_fk(["session_id"], "sessions", ["id"], "CASCADE"),)

    tenant_id: Mapped[UUID] = mapped_column()
    session_id: Mapped[UUID] = mapped_column(primary_key=True)
    question_id: Mapped[UUID] = mapped_column(primary_key=True)
    selected: Mapped[list[str]] = mapped_column(ARRAY(Text))
    client_seq: Mapped[int] = mapped_column(BigInteger)
    client_ts: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    received_at: Mapped[datetime] = _ts()


class SessionEvent(Base):
    __tablename__ = "session_events"
    __table_args__ = (
        UniqueConstraint("session_id", "client_event_id"),
        _tenant_fk(["session_id"], "sessions", ["id"], "CASCADE"),
        CheckConstraint("type IN (" + ", ".join(f"'{t}'" for t in EVENT_TYPES) + ")", name="type"),
    )

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    tenant_id: Mapped[UUID] = mapped_column()
    session_id: Mapped[UUID] = mapped_column()
    client_event_id: Mapped[UUID] = mapped_column()
    type: Mapped[str] = mapped_column(Text)
    client_ts: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    duration_ms: Mapped[int | None] = mapped_column(BigInteger)
    received_at: Mapped[datetime] = _ts()


audit_log = audit_table(metadata)
outbox = outbox_table(metadata)
