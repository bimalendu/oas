"""Request and response schemas for the results API."""

from datetime import datetime
from decimal import Decimal
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

Outcome = Literal["correct", "wrong", "unanswered"]
ResultStatus = Literal["final", "review"]


class _Model(BaseModel):
    model_config = ConfigDict(extra="forbid")


class SectionScore(_Model):
    section_id: UUID
    title: str
    score: Decimal
    max_score: Decimal
    correct: int
    wrong: int
    unanswered: int


class ResultItemIn(_Model):
    question_id: UUID
    selected: list[str] = Field(max_length=8)
    outcome: Outcome
    marks: Decimal


class ResultIn(_Model):
    """Written by the scoring worker; idempotent per session."""

    exam_id: UUID
    user_id: UUID
    paper_set_id: UUID
    score: Decimal
    max_score: Decimal
    section_scores: list[SectionScore]
    status: ResultStatus
    visible_to_candidate: bool = True
    items: list[ResultItemIn] = Field(max_length=2000)


class MyResult(_Model):
    """What a candidate sees: totals and per-section scores. Never per-question correctness,
    which would reveal the answer key."""

    exam_id: UUID
    score: Decimal
    max_score: Decimal
    section_scores: list[SectionScore]
    status: ResultStatus
    scored_at: datetime


class ResultRow(MyResult):
    session_id: UUID
    user_id: UUID
    paper_set_id: UUID


class ResultList(_Model):
    items: list[ResultRow]
    limit: int
    offset: int
