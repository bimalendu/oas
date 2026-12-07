"""The candidate's exam: list, start, autosave, heartbeat, state, events and submit."""

from uuid import UUID

from fastapi import APIRouter
from fastapi.responses import JSONResponse
from sqlalchemy import select

from app.deps import AppSettings, Candidate, KeyWrap, Now, TenantDB, Valkey
from app.models import Enrolment, Exam, ExamPaperSet, Session
from app.schemas import (
    AutosaveRequest,
    AutosaveResponse,
    Clock,
    EventsRequest,
    EventsResult,
    MyExam,
    SavedAnswer,
    SessionBrief,
    SessionState,
    StartRequest,
    StartResponse,
    SubmitRequest,
    SubmitResponse,
)
from app.services import sessions
from oas_common.errors import problem_response

PREFIX = "/api/exam/v1"
router = APIRouter(prefix=PREFIX, tags=["candidate"])


def _clock(s: Session, now: Now) -> Clock:
    return Clock(
        status=s.status,  # type: ignore[arg-type]
        server_deadline=s.server_deadline,
        close_at=s.close_at,
        server_time=now,
    )


def _brief(s: Session) -> SessionBrief:
    return SessionBrief.model_validate(
        {"id": s.id, "status": s.status, "server_deadline": s.server_deadline}
    )


@router.get("/me/exams", response_model=list[MyExam])
async def my_exams(candidate: Candidate, db: TenantDB) -> list[MyExam]:
    rows = await db.execute(
        select(Enrolment, Exam, ExamPaperSet, Session)
        .join(Exam, Exam.id == Enrolment.exam_id)
        .join(
            ExamPaperSet,
            (ExamPaperSet.exam_id == Enrolment.exam_id)
            & (ExamPaperSet.paper_set_id == Enrolment.paper_set_id),
        )
        .outerjoin(Session, Session.enrolment_id == Enrolment.id)
        .where(Enrolment.user_id == candidate.user_id)
        .order_by(Exam.window_start)
    )
    return [
        MyExam(
            exam_id=exam.id,
            title=exam.title,
            window_start=exam.window_start,
            window_end=exam.window_end,
            duration_seconds=exam.duration_seconds,
            total_marks=exam.total_marks,
            bundle_url=eps.bundle_url,
            bundle_sha256=eps.bundle_sha256,
            rules=sessions.rules_of(exam),
            session=_brief(s) if s else None,
        )
        for _e, exam, eps, s in rows
    ]


@router.post(
    "/sessions/start",
    response_model=StartResponse,
    responses={409: {"description": "Not open, closed, submitted, or awaiting device approval"}},
)
async def start(
    body: StartRequest,
    candidate: Candidate,
    db: TenantDB,
    valkey: Valkey,
    wrapper: KeyWrap,
    settings: AppSettings,
    now: Now,
) -> StartResponse | JSONResponse:
    """Start or resume. Returns only the bundle's key and the server deadline: the candidate
    already holds the encrypted bundle from the lobby."""
    result = await sessions.start(
        db,
        valkey,
        wrapper,
        tenant_id=candidate.tenant_id,
        user_id=candidate.user_id,
        exam_id=body.exam_id,
        device_id=body.device_id,
        now=now,
        key_ttl=settings.bundle_key_cache_seconds,
    )
    if result.outcome is sessions.StartOutcome.DEVICE_APPROVAL_REQUIRED:
        # Returned, not raised, so the pending request is committed for the admin to see.
        return problem_response(
            409,
            "device_approval_required",
            "Conflict",
            "This exam was started on another device. Ask the invigilator to approve this one.",
        )
    assert result.paper_set is not None and result.key is not None
    s = result.session
    return StartResponse(
        session_id=s.id,
        exam_id=s.exam_id,
        paper_set_id=s.paper_set_id,
        bundle_url=result.paper_set.bundle_url,
        bundle_sha256=result.paper_set.bundle_sha256,
        key=sessions.encode_key(result.key),
        status=s.status,  # type: ignore[arg-type]
        server_deadline=s.server_deadline,
        close_at=s.close_at,
        server_time=now,
        rules=sessions.rules_of(result.exam),
    )


@router.put("/sessions/{session_id}/responses", response_model=AutosaveResponse)
async def autosave(
    session_id: UUID, body: AutosaveRequest, candidate: Candidate, db: TenantDB, now: Now
) -> AutosaveResponse:
    result = await sessions.autosave(
        db, session_id=session_id, user_id=candidate.user_id, answers=body.answers, now=now
    )
    return AutosaveResponse(
        accepted=result.accepted,
        rejected=result.rejected,
        status=result.session.status,  # type: ignore[arg-type]
        server_deadline=result.session.server_deadline,
        server_time=now,
    )


@router.post("/sessions/{session_id}/heartbeat", response_model=Clock)
async def heartbeat(session_id: UUID, candidate: Candidate, db: TenantDB, now: Now) -> Clock:
    s = await sessions.heartbeat(db, session_id=session_id, user_id=candidate.user_id, now=now)
    return _clock(s, now)


@router.get("/sessions/{session_id}/state", response_model=SessionState)
async def state(session_id: UUID, candidate: Candidate, db: TenantDB, now: Now) -> SessionState:
    """What the server holds, for merging with the device's copy after a reload or crash."""
    s, responses = await sessions.state(db, session_id=session_id, user_id=candidate.user_id)
    return SessionState(
        **_clock(s, now).model_dump(),
        session_id=s.id,
        exam_id=s.exam_id,
        answers=[
            SavedAnswer(question_id=r.question_id, selected=r.selected, client_seq=r.client_seq)
            for r in responses
        ],
    )


@router.post("/sessions/{session_id}/events", response_model=EventsResult)
async def events(
    session_id: UUID, body: EventsRequest, candidate: Candidate, db: TenantDB, now: Now
) -> EventsResult:
    s, recorded = await sessions.record_events(
        db, session_id=session_id, user_id=candidate.user_id, events=body.events, now=now
    )
    return EventsResult(recorded=recorded, server_deadline=s.server_deadline)


@router.post("/sessions/{session_id}/submit", response_model=SubmitResponse)
async def submit(
    session_id: UUID, body: SubmitRequest, candidate: Candidate, db: TenantDB, now: Now
) -> SubmitResponse:
    s = await sessions.submit(
        db, session_id=session_id, user_id=candidate.user_id, client_ts=body.client_ts, now=now
    )
    assert s.submitted_at is not None
    return SubmitResponse(**_clock(s, now).model_dump(), submitted_at=s.submitted_at)
