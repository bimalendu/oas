"""Exams and enrolments (admin side). The tenant is already set on the transaction."""

import base64
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import timedelta
from decimal import Decimal
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from oas_common import audit as audit_mod
from oas_common.errors import Conflict, NotFound

from ..models import Enrolment, Exam, ExamPaperSet, Session, audit_log
from ..schemas import ExamCounts, ExamCreate, ExamOut, ExamRules, ExamSetOut
from .content_client import ContentClient


async def create_exam(
    session: AsyncSession,
    content: ContentClient,
    *,
    tenant_id: UUID,
    actor_user_id: UUID,
    data: ExamCreate,
) -> Exam:
    delivery = await content.paper_delivery(tenant_id, data.paper_id)
    exam = Exam(
        tenant_id=tenant_id,
        title=data.title,
        paper_id=data.paper_id,
        window_start=data.window_start,
        window_end=data.window_end,
        duration_seconds=data.duration_minutes * 60,
        offline_grace_seconds=data.offline_grace_minutes * 60,
        rules=data.rules.model_dump(),
        total_marks=Decimal(delivery["total_marks"]),
        created_by=actor_user_id,
    )
    session.add(exam)
    await session.flush()
    session.add_all(
        ExamPaperSet(
            tenant_id=tenant_id,
            exam_id=exam.id,
            paper_set_id=UUID(s["id"]),
            label=s["label"],
            bundle_url=s["bundle_url"],
            bundle_sha256=s["bundle_sha256"],
            wrapped_key=base64.b64decode(s["wrapped_key"]),
            items=s["items"],
        )
        for s in delivery["sets"]
    )
    await session.flush()
    await audit_mod.record(
        session,
        audit_log,
        tenant_id=tenant_id,
        actor_user_id=actor_user_id,
        action="exam.created",
        target_type="exam",
        target_id=exam.id,
        details={"paper_id": str(data.paper_id), "sets": len(delivery["sets"])},
    )
    return exam


async def get_exam(session: AsyncSession, exam_id: UUID) -> Exam:
    exam = await session.get(Exam, exam_id)
    if exam is None:
        raise NotFound("Exam not found")
    return exam


async def paper_sets(session: AsyncSession, exam_id: UUID) -> Sequence[ExamPaperSet]:
    return (
        (
            await session.execute(
                select(ExamPaperSet)
                .where(ExamPaperSet.exam_id == exam_id)
                .order_by(ExamPaperSet.label)
            )
        )
        .scalars()
        .all()
    )


async def counts(session: AsyncSession, exam_id: UUID) -> ExamCounts:
    enrolled = (
        await session.execute(
            select(func.count()).select_from(Enrolment).where(Enrolment.exam_id == exam_id)
        )
    ).scalar_one()
    row = (
        await session.execute(
            select(
                func.count(),
                func.count().filter(Session.status == "submitted"),
                func.count().filter(Session.needs_review.is_(True)),
                func.count().filter(Session.pending_device_id.is_not(None)),
            ).where(Session.exam_id == exam_id)
        )
    ).one()
    return ExamCounts(
        enrolled=enrolled,
        started=row[0],
        submitted=row[1],
        needs_review=row[2],
        pending_device_approvals=row[3],
    )


async def exam_out(session: AsyncSession, exam: Exam) -> ExamOut:
    sets = await paper_sets(session, exam.id)
    return ExamOut(
        id=exam.id,
        title=exam.title,
        paper_id=exam.paper_id,
        window_start=exam.window_start,
        window_end=exam.window_end,
        duration_seconds=exam.duration_seconds,
        offline_grace_seconds=exam.offline_grace_seconds,
        rules=ExamRules.model_validate(exam.rules),
        total_marks=exam.total_marks,
        sets=[ExamSetOut(paper_set_id=s.paper_set_id, label=s.label) for s in sets],
        counts=await counts(session, exam.id),
    )


async def list_exams(session: AsyncSession, *, limit: int, offset: int) -> Sequence[Exam]:
    return (
        (
            await session.execute(
                select(Exam).order_by(Exam.window_start.desc()).limit(limit).offset(offset)
            )
        )
        .scalars()
        .all()
    )


async def enrol(
    session: AsyncSession,
    *,
    tenant_id: UUID,
    actor_user_id: UUID,
    exam_id: UUID,
    user_ids: Sequence[UUID],
) -> tuple[int, int]:
    """Enrol candidates, spreading them across the paper's sets in turn. Re-enrolling is a
    no-op. User ids are not checked against identity (another module); RLS keeps every row
    inside the tenant, and an id that isn't a candidate simply never signs in."""
    exam = await session.get(Exam, exam_id, with_for_update=True)
    if exam is None:
        raise NotFound("Exam not found")
    sets = await paper_sets(session, exam_id)
    if not sets:
        raise Conflict("The exam has no paper sets")
    existing = set(
        (await session.execute(select(Enrolment.user_id).where(Enrolment.exam_id == exam_id)))
        .scalars()
        .all()
    )
    new_ids = [u for u in dict.fromkeys(user_ids) if u not in existing]
    start = len(existing)
    session.add_all(
        Enrolment(
            tenant_id=tenant_id,
            exam_id=exam_id,
            user_id=user_id,
            paper_set_id=sets[(start + i) % len(sets)].paper_set_id,
        )
        for i, user_id in enumerate(new_ids)
    )
    await session.flush()
    if new_ids:
        await audit_mod.record(
            session,
            audit_log,
            tenant_id=tenant_id,
            actor_user_id=actor_user_id,
            action="exam.enrolled",
            target_type="exam",
            target_id=exam_id,
            details={"count": len(new_ids)},
        )
    return len(new_ids), len(user_ids) - len(new_ids)


@dataclass(frozen=True, slots=True)
class EnrolmentView:
    enrolment: Enrolment
    label: str
    session: Session | None


async def list_enrolments(session: AsyncSession, exam_id: UUID) -> list[EnrolmentView]:
    await get_exam(session, exam_id)
    labels = {s.paper_set_id: s.label for s in await paper_sets(session, exam_id)}
    rows = await session.execute(
        select(Enrolment, Session)
        .outerjoin(Session, Session.enrolment_id == Enrolment.id)
        .where(Enrolment.exam_id == exam_id)
        .order_by(Enrolment.created_at, Enrolment.id)
    )
    return [EnrolmentView(e, labels[e.paper_set_id], s) for e, s in rows]


async def approve_device(
    session: AsyncSession, *, tenant_id: UUID, actor_user_id: UUID, session_id: UUID
) -> Session:
    exam_session = await session.get(Session, session_id, with_for_update=True)
    if exam_session is None:
        raise NotFound("Session not found")
    if exam_session.pending_device_id is None:
        raise Conflict("No device switch is waiting for approval")
    exam_session.device_id = exam_session.pending_device_id
    exam_session.pending_device_id = None
    await session.flush()
    await audit_mod.record(
        session,
        audit_log,
        tenant_id=tenant_id,
        actor_user_id=actor_user_id,
        action="session.device_approved",
        target_type="exam_session",
        target_id=session_id,
    )
    return exam_session


def grace(exam: Exam) -> timedelta:
    return timedelta(seconds=exam.offline_grace_seconds)
