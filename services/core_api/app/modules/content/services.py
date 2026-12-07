"""content business logic. Every function runs inside a transaction whose tenant is already set,
so RLS scopes every statement; tenant_id arguments only fill columns on insert."""

import base64
import hashlib
import json
import random
import secrets
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import delete, func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from oas_common import audit as audit_log_mod
from oas_common import bundle_crypto
from oas_common.bundle_crypto import KeyWrapper
from oas_common.errors import BadRequest, Conflict, NotFound
from oas_common.outbox import emit
from oas_common.storage import ObjectStore

from . import richtext
from .models import (
    AnswerKey,
    Media,
    Option,
    Paper,
    PaperSection,
    PaperSectionQuestion,
    PaperSet,
    PaperSetItem,
    Question,
    Subject,
    audit_log,
    outbox,
)
from .schemas import QuestionIn, SectionIn

BUNDLE_FORMAT = 1


def _now() -> datetime:
    return datetime.now(UTC)


async def audit(
    session: AsyncSession,
    *,
    tenant_id: UUID,
    actor_user_id: UUID | None,
    action: str,
    target_type: str,
    target_id: UUID | None,
    details: dict[str, Any] | None = None,
) -> None:
    await audit_log_mod.record(
        session,
        audit_log,
        tenant_id=tenant_id,
        actor_user_id=actor_user_id,
        action=action,
        target_type=target_type,
        target_id=target_id,
        details=details,
    )


# --- subjects ----------------------------------------------------------------------------


async def list_subjects(session: AsyncSession) -> Sequence[Subject]:
    return (await session.execute(select(Subject).order_by(Subject.name))).scalars().all()


async def create_subject(session: AsyncSession, *, tenant_id: UUID, name: str) -> Subject:
    subject = Subject(tenant_id=tenant_id, name=name)
    session.add(subject)
    try:
        async with session.begin_nested():
            await session.flush()
    except IntegrityError as exc:
        raise Conflict("A subject with this name already exists") from exc
    return subject


# --- questions ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class QuestionView:
    question: Question
    options: list[Option]
    correct_keys: list[str]


async def _check_media(session: AsyncSession, docs: Sequence[dict[str, Any]]) -> None:
    wanted = set().union(*(richtext.media_ids(d) for d in docs))
    if not wanted:
        return
    found = set(
        (await session.execute(select(Media.id).where(Media.id.in_(wanted)))).scalars().all()
    )
    if wanted - found:
        raise BadRequest("Content refers to an image that doesn't exist")


async def _check_subject(session: AsyncSession, subject_id: UUID | None) -> None:
    if subject_id is not None and await session.get(Subject, subject_id) is None:
        raise BadRequest("Unknown subject")


async def get_question(session: AsyncSession, question_id: UUID) -> QuestionView:
    question = await session.get(Question, question_id)
    if question is None:
        raise NotFound("Question not found")
    options = (
        (
            await session.execute(
                select(Option).where(Option.question_id == question_id).order_by(Option.position)
            )
        )
        .scalars()
        .all()
    )
    key = await session.get(AnswerKey, question_id)
    return QuestionView(question, list(options), sorted(key.correct_keys) if key else [])


async def _write_options_and_key(
    session: AsyncSession, *, tenant_id: UUID, question_id: UUID, data: QuestionIn
) -> None:
    await session.execute(delete(Option).where(Option.question_id == question_id))
    session.add_all(
        Option(
            tenant_id=tenant_id,
            question_id=question_id,
            option_key=o.key,
            position=i,
            body_json=o.body,
        )
        for i, o in enumerate(data.options)
    )
    key = await session.get(AnswerKey, question_id)
    if key is None:
        session.add(
            AnswerKey(
                tenant_id=tenant_id,
                question_id=question_id,
                correct_keys=sorted(data.correct_keys),
            )
        )
    else:
        key.correct_keys = sorted(data.correct_keys)
        key.updated_at = _now()
    await session.flush()


async def create_question(
    session: AsyncSession, *, tenant_id: UUID, actor_user_id: UUID, data: QuestionIn
) -> QuestionView:
    await _check_subject(session, data.subject_id)
    await _check_media(session, [data.body, *(o.body for o in data.options)])
    question = Question(
        tenant_id=tenant_id,
        subject_id=data.subject_id,
        type=data.type,
        body_json=data.body,
        locale=data.locale,
        difficulty=data.difficulty,
        tags=data.tags,
        created_by=actor_user_id,
    )
    session.add(question)
    await session.flush()
    await _write_options_and_key(session, tenant_id=tenant_id, question_id=question.id, data=data)
    await audit(
        session,
        tenant_id=tenant_id,
        actor_user_id=actor_user_id,
        action="question.created",
        target_type="question",
        target_id=question.id,
    )
    await session.refresh(question)
    return await get_question(session, question.id)


async def update_question(
    session: AsyncSession,
    *,
    tenant_id: UUID,
    actor_user_id: UUID,
    question_id: UUID,
    data: QuestionIn,
) -> QuestionView:
    """Replace a question. Any edit sends it back to draft for another review; published
    papers are unaffected because their sets hold their own snapshot."""
    question = await session.get(Question, question_id, with_for_update=True)
    if question is None:
        raise NotFound("Question not found")
    await _check_subject(session, data.subject_id)
    await _check_media(session, [data.body, *(o.body for o in data.options)])
    previous = await get_question(session, question_id)
    key_changed = previous.correct_keys != sorted(data.correct_keys)
    question.subject_id = data.subject_id
    question.type = data.type
    question.body_json = data.body
    question.locale = data.locale
    question.difficulty = data.difficulty
    question.tags = data.tags
    question.status = "draft"
    question.review_note = None
    question.version = question.version + 1
    question.updated_at = _now()
    await session.flush()
    await _write_options_and_key(session, tenant_id=tenant_id, question_id=question_id, data=data)
    await audit(
        session,
        tenant_id=tenant_id,
        actor_user_id=actor_user_id,
        action="question.updated",
        target_type="question",
        target_id=question_id,
        details={"version": question.version, "answer_key_changed": key_changed},
    )
    await session.refresh(question)
    return await get_question(session, question_id)


async def delete_question(
    session: AsyncSession, *, tenant_id: UUID, actor_user_id: UUID, question_id: UUID
) -> None:
    question = await session.get(Question, question_id)
    if question is None:
        raise NotFound("Question not found")
    try:
        async with session.begin_nested():
            await session.delete(question)
            await session.flush()
    except IntegrityError as exc:
        raise Conflict("The question is used in a paper") from exc
    await audit(
        session,
        tenant_id=tenant_id,
        actor_user_id=actor_user_id,
        action="question.deleted",
        target_type="question",
        target_id=question_id,
    )


async def list_questions(
    session: AsyncSession,
    *,
    status: str | None,
    subject_id: UUID | None,
    tag: str | None,
    limit: int,
    offset: int,
) -> Sequence[Question]:
    query = select(Question).order_by(Question.updated_at.desc(), Question.id)
    if status:
        query = query.where(Question.status == status)
    if subject_id:
        query = query.where(Question.subject_id == subject_id)
    if tag:
        query = query.where(Question.tags.contains([tag.lower()]))
    return (await session.execute(query.limit(limit).offset(offset))).scalars().all()


async def submit_for_review(
    session: AsyncSession, *, tenant_id: UUID, actor_user_id: UUID, question_id: UUID
) -> QuestionView:
    question = await session.get(Question, question_id, with_for_update=True)
    if question is None:
        raise NotFound("Question not found")
    if question.status != "draft":
        raise Conflict("Only a draft can be submitted for review")
    question.status = "in_review"
    question.updated_at = _now()
    await session.flush()
    await audit(
        session,
        tenant_id=tenant_id,
        actor_user_id=actor_user_id,
        action="question.submitted",
        target_type="question",
        target_id=question_id,
    )
    await session.refresh(question)
    return await get_question(session, question_id)


async def review_question(
    session: AsyncSession,
    *,
    tenant_id: UUID,
    actor_user_id: UUID,
    question_id: UUID,
    approve: bool,
    note: str | None,
) -> QuestionView:
    question = await session.get(Question, question_id, with_for_update=True)
    if question is None:
        raise NotFound("Question not found")
    if question.status != "in_review":
        raise Conflict("The question is not waiting for review")
    question.status = "approved" if approve else "draft"
    question.review_note = note
    question.updated_at = _now()
    await session.flush()
    await audit(
        session,
        tenant_id=tenant_id,
        actor_user_id=actor_user_id,
        action="question.approved" if approve else "question.returned",
        target_type="question",
        target_id=question_id,
        details={"version": question.version},
    )
    await session.refresh(question)
    return await get_question(session, question_id)


# --- media -------------------------------------------------------------------------------

_SIGNATURES: tuple[tuple[str, bytes, int], ...] = (
    ("image/png", b"\x89PNG\r\n\x1a\n", 0),
    ("image/jpeg", b"\xff\xd8\xff", 0),
    ("image/gif", b"GIF87a", 0),
    ("image/gif", b"GIF89a", 0),
    ("image/webp", b"WEBP", 8),
)


def sniff_image(data: bytes) -> str | None:
    """The image type from its magic bytes; the client's Content-Type is not trusted."""
    for content_type, magic, offset in _SIGNATURES:
        if data[offset : offset + len(magic)] == magic:
            if content_type == "image/webp" and not data.startswith(b"RIFF"):
                continue
            return content_type
    return None


async def store_media(
    session: AsyncSession,
    store: ObjectStore,
    *,
    tenant_id: UUID,
    actor_user_id: UUID,
    data: bytes,
    max_bytes: int,
) -> Media:
    if not data:
        raise BadRequest("Empty upload")
    if len(data) > max_bytes:
        raise BadRequest(f"Images must be at most {max_bytes // 1024} KB")
    content_type = sniff_image(data)
    if content_type is None:
        raise BadRequest("Upload a PNG, JPEG, WebP or GIF image")
    media_id = uuid4()
    key = f"{tenant_id}/{media_id}"
    await store.put(store.settings.media_bucket, key, data, content_type=content_type)
    media = Media(
        id=media_id,
        tenant_id=tenant_id,
        content_type=content_type,
        byte_size=len(data),
        sha256=hashlib.sha256(data).hexdigest(),
        storage_key=key,
        created_by=actor_user_id,
    )
    session.add(media)
    await session.flush()
    await audit(
        session,
        tenant_id=tenant_id,
        actor_user_id=actor_user_id,
        action="media.uploaded",
        target_type="media",
        target_id=media_id,
    )
    return media


async def get_media(session: AsyncSession, media_id: UUID) -> Media:
    media = await session.get(Media, media_id)
    if media is None:
        raise NotFound("Image not found")
    return media


# --- papers ------------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class SectionView:
    section: PaperSection
    questions: list[Question]


@dataclass(frozen=True, slots=True)
class PaperView:
    paper: Paper
    sections: list[SectionView]
    sets: list[PaperSet]

    @property
    def question_count(self) -> int:
        return sum(len(s.questions) for s in self.sections)

    @property
    def total_marks(self) -> Decimal:
        return sum((s.section.marks_correct * len(s.questions) for s in self.sections), Decimal(0))


async def create_paper(
    session: AsyncSession, *, tenant_id: UUID, actor_user_id: UUID, title: str
) -> PaperView:
    paper = Paper(tenant_id=tenant_id, title=title, created_by=actor_user_id)
    session.add(paper)
    await session.flush()
    await audit(
        session,
        tenant_id=tenant_id,
        actor_user_id=actor_user_id,
        action="paper.created",
        target_type="paper",
        target_id=paper.id,
    )
    return await get_paper(session, paper.id)


async def get_paper(session: AsyncSession, paper_id: UUID) -> PaperView:
    paper = await session.get(Paper, paper_id, populate_existing=True)
    if paper is None:
        raise NotFound("Paper not found")
    sections = (
        (
            await session.execute(
                select(PaperSection)
                .where(PaperSection.paper_id == paper_id)
                .order_by(PaperSection.position)
            )
        )
        .scalars()
        .all()
    )
    rows = await session.execute(
        select(PaperSectionQuestion.section_id, Question)
        .join(Question, Question.id == PaperSectionQuestion.question_id)
        .where(PaperSectionQuestion.section_id.in_([s.id for s in sections]))
        .order_by(PaperSectionQuestion.position)
    )
    by_section: dict[UUID, list[Question]] = {s.id: [] for s in sections}
    for section_id, question in rows:
        by_section[section_id].append(question)
    sets = (
        (
            await session.execute(
                select(PaperSet).where(PaperSet.paper_id == paper_id).order_by(PaperSet.label)
            )
        )
        .scalars()
        .all()
    )
    return PaperView(paper, [SectionView(s, by_section[s.id]) for s in sections], list(sets))


async def list_papers(session: AsyncSession, *, limit: int, offset: int) -> list[PaperView]:
    ids = (
        (
            await session.execute(
                select(Paper.id).order_by(Paper.updated_at.desc()).limit(limit).offset(offset)
            )
        )
        .scalars()
        .all()
    )
    return [await get_paper(session, pid) for pid in ids]


async def update_paper(
    session: AsyncSession,
    *,
    tenant_id: UUID,
    actor_user_id: UUID,
    paper_id: UUID,
    title: str,
    sections: Sequence[SectionIn],
) -> PaperView:
    paper = await session.get(Paper, paper_id, with_for_update=True)
    if paper is None:
        raise NotFound("Paper not found")
    if paper.status != "draft":
        raise Conflict("A published paper can't be changed")
    question_ids = {q for s in sections for q in s.question_ids}
    if question_ids:
        found = set(
            (await session.execute(select(Question.id).where(Question.id.in_(question_ids))))
            .scalars()
            .all()
        )
        if question_ids - found:
            raise BadRequest("Unknown question in paper")

    await session.execute(delete(PaperSection).where(PaperSection.paper_id == paper_id))
    await session.flush()
    for position, s in enumerate(sections):
        section = PaperSection(
            tenant_id=tenant_id,
            paper_id=paper_id,
            position=position,
            title=s.title,
            marks_correct=s.marks_correct,
            marks_wrong=s.marks_wrong,
            shuffle_questions=s.shuffle_questions,
            shuffle_options=s.shuffle_options,
        )
        session.add(section)
        await session.flush()
        session.add_all(
            PaperSectionQuestion(
                tenant_id=tenant_id, section_id=section.id, question_id=qid, position=i
            )
            for i, qid in enumerate(s.question_ids)
        )
    paper.title = title
    paper.updated_at = _now()
    await session.flush()
    await audit(
        session,
        tenant_id=tenant_id,
        actor_user_id=actor_user_id,
        action="paper.updated",
        target_type="paper",
        target_id=paper_id,
    )
    return await get_paper(session, paper_id)


@dataclass(frozen=True, slots=True)
class _Prepared:
    question: Question
    options: list[Option]
    correct_keys: list[str]


async def _prepare_questions(session: AsyncSession, view: PaperView) -> dict[UUID, _Prepared]:
    if not view.sections:
        raise Conflict("Add at least one section")
    problems: list[str] = []
    prepared: dict[UUID, _Prepared] = {}
    for number, s in enumerate(view.sections, start=1):
        if not s.questions:
            problems.append(f"section {number} has no questions")
        for q in s.questions:
            if q.status != "approved":
                problems.append("every question must be approved")
                continue
            qv = await get_question(session, q.id)
            keys = {o.option_key for o in qv.options}
            ok = bool(qv.correct_keys) and set(qv.correct_keys) <= keys
            if q.type == "single":
                ok = ok and len(qv.correct_keys) == 1
            if not ok:
                problems.append("every question needs a valid answer key")
                continue
            prepared[q.id] = _Prepared(q, qv.options, qv.correct_keys)
    if problems:
        raise Conflict("Can't publish: " + "; ".join(sorted(set(problems))))
    return prepared


async def _media_data_uris(
    session: AsyncSession, store: ObjectStore, prepared: dict[UUID, _Prepared]
) -> dict[str, str]:
    docs = [p.question.body_json for p in prepared.values()]
    docs += [o.body_json for p in prepared.values() for o in p.options]
    wanted = set().union(*(richtext.media_ids(d) for d in docs)) if docs else set()
    uris: dict[str, str] = {}
    for media_id in sorted(wanted):
        media = await get_media(session, media_id)
        obj = await store.get(store.settings.media_bucket, media.storage_key)
        uris[str(media_id)] = (
            f"data:{media.content_type};base64,{base64.b64encode(obj.body).decode()}"
        )
    return uris


async def publish_paper(
    session: AsyncSession,
    store: ObjectStore,
    wrapper: KeyWrapper,
    *,
    tenant_id: UUID,
    actor_user_id: UUID,
    paper_id: UUID,
    set_count: int,
) -> PaperView:
    """Freeze the paper into `set_count` sets (A, B, …). Set A keeps the authored order; the
    others shuffle questions and options where the section allows it. Each set becomes an
    AES-GCM encrypted bundle in object storage, with no answer keys inside."""
    paper = await session.get(Paper, paper_id, with_for_update=True)
    if paper is None:
        raise NotFound("Paper not found")
    if paper.status != "draft":
        raise Conflict("The paper is already published")
    view = await get_paper(session, paper_id)
    prepared = await _prepare_questions(session, view)
    media = await _media_data_uris(session, store, prepared)
    rng = random.Random(secrets.randbits(128))

    set_ids: list[UUID] = []
    for index in range(set_count):
        label = chr(ord("A") + index)
        set_id = uuid4()
        bundle_sections: list[dict[str, Any]] = []
        items: list[PaperSetItem] = []
        number = 0
        for sv in view.sections:
            section = sv.section
            questions = list(sv.questions)
            if index > 0 and section.shuffle_questions:
                rng.shuffle(questions)
            bundle_questions = []
            for q in questions:
                number += 1
                p = prepared[q.id]
                options = list(p.options)
                if index > 0 and section.shuffle_options:
                    rng.shuffle(options)
                bundle_questions.append(
                    {
                        "id": str(q.id),
                        "number": number,
                        "type": q.type,
                        "locale": q.locale,
                        "body": q.body_json,
                        "options": [{"key": o.option_key, "body": o.body_json} for o in options],
                    }
                )
                items.append(
                    PaperSetItem(
                        tenant_id=tenant_id,
                        paper_set_id=set_id,
                        question_id=q.id,
                        section_id=section.id,
                        position=number,
                        question_type=q.type,
                        option_order=[o.option_key for o in options],
                        correct_keys=p.correct_keys,
                    )
                )
            bundle_sections.append(
                {
                    "id": str(section.id),
                    "title": section.title,
                    "marks_correct": str(section.marks_correct),
                    "marks_wrong": str(section.marks_wrong),
                    "questions": bundle_questions,
                }
            )
        bundle = {
            "format": BUNDLE_FORMAT,
            "paper_id": str(paper_id),
            "paper_set_id": str(set_id),
            "label": label,
            "title": paper.title,
            "sections": bundle_sections,
            "media": media,
        }
        plaintext = json.dumps(bundle, ensure_ascii=False, separators=(",", ":")).encode()
        key = bundle_crypto.new_key()
        blob = bundle_crypto.encrypt(key, plaintext, set_id)
        digest = hashlib.sha256(blob).hexdigest()
        path = f"{tenant_id}/{set_id}/{digest[:32]}.bin"
        await store.put(
            store.settings.bundle_bucket,
            path,
            blob,
            content_type="application/octet-stream",
            # Content-addressed, so the CDN and the service worker may cache it forever.
            cache_control="public, max-age=31536000, immutable",
        )
        session.add(
            PaperSet(
                id=set_id,
                tenant_id=tenant_id,
                paper_id=paper_id,
                label=label,
                bundle_path=path,
                bundle_sha256=digest,
                bundle_bytes=len(blob),
                wrapped_key=wrapper.wrap(key, set_id),
            )
        )
        await session.flush()
        session.add_all(items)
        await session.flush()
        set_ids.append(set_id)

    await session.execute(
        update(Paper)
        .where(Paper.id == paper_id)
        .values(status="published", published_at=func.now(), updated_at=func.now())
    )
    await audit(
        session,
        tenant_id=tenant_id,
        actor_user_id=actor_user_id,
        action="paper.published",
        target_type="paper",
        target_id=paper_id,
        details={"sets": len(set_ids), "questions": len(prepared)},
    )
    await emit(
        session,
        outbox,
        tenant_id=tenant_id,
        event_type="paper.published",
        payload={"paper_id": str(paper_id), "paper_set_ids": [str(s) for s in set_ids]},
    )
    return await get_paper(session, paper_id)


# --- internal: delivery and scoring --------------------------------------------------------


async def set_items(
    session: AsyncSession, set_ids: Sequence[UUID]
) -> dict[UUID, list[PaperSetItem]]:
    rows = (
        (
            await session.execute(
                select(PaperSetItem)
                .where(PaperSetItem.paper_set_id.in_(set_ids))
                .order_by(PaperSetItem.position)
            )
        )
        .scalars()
        .all()
    )
    out: dict[UUID, list[PaperSetItem]] = {s: [] for s in set_ids}
    for item in rows:
        out[item.paper_set_id].append(item)
    return out


async def get_paper_set(session: AsyncSession, paper_set_id: UUID) -> PaperSet:
    paper_set = await session.get(PaperSet, paper_set_id)
    if paper_set is None:
        raise NotFound("Paper set not found")
    return paper_set
