"""Request and response schemas for the content API."""

from datetime import datetime
from decimal import Decimal
from typing import Annotated, Any, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

from .richtext import Doc

QuestionType = Literal["single", "multiple"]
QuestionStatus = Literal["draft", "in_review", "approved"]
Locale = Literal["en", "or"]
OptionKey = Literal["A", "B", "C", "D", "E", "F", "G", "H"]
Title = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]
Tag = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=40)]
Marks = Annotated[Decimal, Field(max_digits=6, decimal_places=2)]


class _Model(BaseModel):
    model_config = ConfigDict(extra="forbid")


class SubjectIn(_Model):
    name: Title


class SubjectOut(_Model):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    name: str


class OptionIn(_Model):
    key: OptionKey
    body: Doc


class OptionOut(_Model):
    key: str
    body: dict[str, Any]


class QuestionIn(_Model):
    subject_id: UUID | None = None
    type: QuestionType
    locale: Locale
    difficulty: Annotated[int, Field(ge=1, le=5)] | None = None
    tags: list[Tag] = Field(default_factory=list, max_length=20)
    body: Doc
    options: list[OptionIn] = Field(min_length=2, max_length=8)
    correct_keys: list[OptionKey] = Field(min_length=1, max_length=8)

    @model_validator(mode="after")
    def _consistent(self) -> "QuestionIn":
        keys = [o.key for o in self.options]
        expected = ["A", "B", "C", "D", "E", "F", "G", "H"][: len(keys)]
        if keys != expected:
            raise ValueError("options must be keyed A, B, C… in order")
        correct = set(self.correct_keys)
        if len(correct) != len(self.correct_keys) or not correct <= set(keys):
            raise ValueError("correct_keys must be distinct option keys")
        if self.type == "single" and len(correct) != 1:
            raise ValueError("a single-choice question has exactly one correct option")
        self.tags = sorted({t.lower() for t in self.tags})
        return self


class QuestionSummary(_Model):
    id: UUID
    subject_id: UUID | None
    type: QuestionType
    locale: Locale
    difficulty: int | None
    tags: list[str]
    status: QuestionStatus
    preview: str
    version: int
    created_by: UUID
    updated_at: datetime


class QuestionOut(QuestionSummary):
    body: dict[str, Any]
    options: list[OptionOut]
    # Shown to staff (authors, reviewers, admins) only; candidates never reach this API.
    correct_keys: list[str]
    review_note: str | None


class QuestionList(_Model):
    items: list[QuestionSummary]
    limit: int
    offset: int


class ReviewDecision(_Model):
    decision: Literal["approve", "return"]
    note: Annotated[str, StringConstraints(strip_whitespace=True, max_length=2000)] | None = None

    @model_validator(mode="after")
    def _note_on_return(self) -> "ReviewDecision":
        if self.decision == "return" and not self.note:
            raise ValueError("say what needs changing when returning a question")
        return self


class MediaOut(_Model):
    id: UUID
    content_type: str
    byte_size: int


class PaperIn(_Model):
    title: Title


class SectionIn(_Model):
    title: Title
    marks_correct: Annotated[Marks, Field(gt=0, le=1000)]
    marks_wrong: Annotated[Marks, Field(ge=0, le=1000)] = Decimal(0)
    shuffle_questions: bool = False
    shuffle_options: bool = False
    question_ids: list[UUID] = Field(default_factory=list, max_length=500)


class PaperStructure(_Model):
    title: Title
    sections: list[SectionIn] = Field(max_length=20)

    @model_validator(mode="after")
    def _unique_questions(self) -> "PaperStructure":
        ids = [q for s in self.sections for q in s.question_ids]
        if len(set(ids)) != len(ids):
            raise ValueError("a question can appear only once in a paper")
        return self


class SectionOut(_Model):
    id: UUID
    title: str
    marks_correct: Decimal
    marks_wrong: Decimal
    shuffle_questions: bool
    shuffle_options: bool
    questions: list[QuestionSummary]


class PaperSetOut(_Model):
    id: UUID
    label: str
    bundle_url: str
    bundle_bytes: int


class PaperSummary(_Model):
    id: UUID
    title: str
    status: Literal["draft", "published"]
    question_count: int
    total_marks: Decimal
    updated_at: datetime
    published_at: datetime | None


class PaperOut(PaperSummary):
    sections: list[SectionOut]
    sets: list[PaperSetOut]


class PublishRequest(_Model):
    set_count: Annotated[int, Field(ge=1, le=8)] = 1


# --- internal (exam-api and workers) -------------------------------------------------------


class DeliveryItem(_Model):
    question_id: UUID
    section_id: UUID
    type: QuestionType
    option_keys: list[str]


class DeliverySet(_Model):
    id: UUID
    label: str
    bundle_url: str
    bundle_sha256: str
    wrapped_key: str  # base64; only exam-api (holding the KEK) can unwrap it
    items: list[DeliveryItem]


class DeliverySection(_Model):
    id: UUID
    title: str
    marks_correct: Decimal
    marks_wrong: Decimal


class PaperDelivery(_Model):
    paper_id: UUID
    title: str
    total_marks: Decimal
    sections: list[DeliverySection]
    sets: list[DeliverySet]


class ScoringItem(_Model):
    question_id: UUID
    section_id: UUID
    type: QuestionType
    correct_keys: list[str]


class ScoringKey(_Model):
    paper_set_id: UUID
    paper_id: UUID
    sections: list[DeliverySection]
    items: list[ScoringItem]
