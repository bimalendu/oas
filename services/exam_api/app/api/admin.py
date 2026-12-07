"""Exam administration: create exams on published papers, enrol candidates, watch sessions,
approve device switches."""

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Query, status

from app.deps import Admin, Content, TenantDB
from app.schemas import EnrolmentRow, EnrolRequest, EnrolResult, ExamCreate, ExamOut
from app.services import exams

PREFIX = "/api/exam/v1"
router = APIRouter(prefix=PREFIX, tags=["exams"])


@router.post("/exams", response_model=ExamOut, status_code=status.HTTP_201_CREATED)
async def create_exam(body: ExamCreate, admin: Admin, db: TenantDB, content: Content) -> ExamOut:
    exam = await exams.create_exam(
        db, content, tenant_id=admin.tenant_id, actor_user_id=admin.user_id, data=body
    )
    return await exams.exam_out(db, exam)


@router.get("/exams", response_model=list[ExamOut])
async def list_exams(
    _admin: Admin,
    db: TenantDB,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> list[ExamOut]:
    return [
        await exams.exam_out(db, e) for e in await exams.list_exams(db, limit=limit, offset=offset)
    ]


@router.get("/exams/{exam_id}", response_model=ExamOut)
async def get_exam(exam_id: UUID, _admin: Admin, db: TenantDB) -> ExamOut:
    return await exams.exam_out(db, await exams.get_exam(db, exam_id))


@router.post("/exams/{exam_id}/enrolments", response_model=EnrolResult)
async def enrol(exam_id: UUID, body: EnrolRequest, admin: Admin, db: TenantDB) -> EnrolResult:
    enrolled, already = await exams.enrol(
        db,
        tenant_id=admin.tenant_id,
        actor_user_id=admin.user_id,
        exam_id=exam_id,
        user_ids=body.user_ids,
    )
    return EnrolResult(enrolled=enrolled, already_enrolled=already)


@router.get("/exams/{exam_id}/enrolments", response_model=list[EnrolmentRow])
async def list_enrolments(exam_id: UUID, _admin: Admin, db: TenantDB) -> list[EnrolmentRow]:
    rows = []
    for view in await exams.list_enrolments(db, exam_id):
        s = view.session
        rows.append(
            EnrolmentRow(
                user_id=view.enrolment.user_id,
                paper_set_label=view.label,
                session_id=s.id if s else None,
                session_status=s.status if s else None,  # type: ignore[arg-type]
                started_at=s.started_at if s else None,
                submitted_at=s.submitted_at if s else None,
                submit_reason=s.submit_reason if s else None,
                needs_review=bool(s and s.needs_review),
                review_reasons=list(s.review_reasons) if s else [],
                offline_ms=s.offline_ms if s else 0,
                awaiting_device_approval=bool(s and s.pending_device_id),
            )
        )
    return rows


@router.post("/sessions/{session_id}/approve-device", status_code=status.HTTP_204_NO_CONTENT)
async def approve_device(session_id: UUID, admin: Admin, db: TenantDB) -> None:
    await exams.approve_device(
        db, tenant_id=admin.tenant_id, actor_user_id=admin.user_id, session_id=session_id
    )
