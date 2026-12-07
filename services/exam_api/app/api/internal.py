"""Internal routes for workers: the deadline sweeper and scoring input."""

from uuid import UUID

from fastapi import APIRouter, Depends

from app.deps import InternalTenantDB, Now, Sessionmaker
from app.schemas import ScoringAnswer, ScoringData, SweepResult
from app.services import sessions
from oas_common.internal import INTERNAL_PREFIX, require_internal

router = APIRouter(
    prefix=f"{INTERNAL_PREFIX}/exam",
    tags=["internal"],
    dependencies=[Depends(require_internal)],
    include_in_schema=False,
)


@router.post("/sessions/close-expired", response_model=SweepResult)
async def close_expired(sessionmaker: Sessionmaker, now: Now) -> SweepResult:
    """Submit sessions whose deadline plus grace has passed (Celery beat calls this)."""
    return SweepResult(closed=await sessions.close_expired(sessionmaker, now=now))


@router.get("/sessions/{session_id}/scoring", response_model=ScoringData)
async def scoring(session_id: UUID, db: InternalTenantDB) -> ScoringData:
    s, exam, responses = await sessions.scoring_data(db, session_id)
    return ScoringData(
        session_id=s.id,
        exam_id=s.exam_id,
        user_id=s.user_id,
        paper_set_id=s.paper_set_id,
        status=s.status,  # type: ignore[arg-type]
        needs_review=s.needs_review,
        show_results=sessions.rules_of(exam).show_results,
        answers=[ScoringAnswer(question_id=r.question_id, selected=r.selected) for r in responses],
    )
