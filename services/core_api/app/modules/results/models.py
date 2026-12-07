"""ORM models for the `results` schema.

Phase 2 stores every scored result with stored_with_consent = false; phase 3 adds the consent
check (store only with consent, otherwise show once and keep anonymised aggregates).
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

SCHEMA = "results"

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


class Result(Base):
    __tablename__ = "results"
    __table_args__ = (
        UniqueConstraint("tenant_id", "id"),
        UniqueConstraint("tenant_id", "session_id"),
        CheckConstraint("status IN ('final', 'review')", name="status"),
        Index("ix_results_tenant_id_exam_id", "tenant_id", "exam_id"),
        Index("ix_results_user_id", "user_id"),
    )

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    tenant_id: Mapped[UUID] = mapped_column()
    session_id: Mapped[UUID] = mapped_column()
    exam_id: Mapped[UUID] = mapped_column()
    user_id: Mapped[UUID] = mapped_column()
    paper_set_id: Mapped[UUID] = mapped_column()
    score: Mapped[Decimal] = mapped_column(Numeric(8, 2))
    max_score: Mapped[Decimal] = mapped_column(Numeric(8, 2))
    section_scores: Mapped[list[dict[str, Any]]] = mapped_column(JSONB)
    # 'review' when the session was flagged (e.g. answers synced after the deadline).
    status: Mapped[str] = mapped_column(Text)
    visible_to_candidate: Mapped[bool] = mapped_column(Boolean, server_default=text("true"))
    stored_with_consent: Mapped[bool] = mapped_column(Boolean, server_default=text("false"))
    scored_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class ResultItem(Base):
    __tablename__ = "result_items"
    __table_args__ = (
        ForeignKeyConstraint(
            ["tenant_id", "result_id"], ["results.tenant_id", "results.id"], ondelete="CASCADE"
        ),
        CheckConstraint("outcome IN ('correct', 'wrong', 'unanswered')", name="outcome"),
    )

    tenant_id: Mapped[UUID] = mapped_column()
    result_id: Mapped[UUID] = mapped_column(primary_key=True)
    question_id: Mapped[UUID] = mapped_column(primary_key=True)
    selected: Mapped[list[str]] = mapped_column(ARRAY(Text))
    outcome: Mapped[str] = mapped_column(Text)
    marks: Mapped[Decimal] = mapped_column(Numeric(6, 2))


audit_log = audit_table(metadata)
outbox = outbox_table(metadata)
