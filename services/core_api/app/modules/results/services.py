"""results business logic (tenant already set on the transaction)."""

from collections.abc import Sequence
from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from oas_common import audit as audit_mod
from oas_common.errors import NotFound
from oas_common.outbox import emit

from .models import Result, ResultItem, audit_log, outbox
from .schemas import ResultIn


async def record_result(
    session: AsyncSession, *, tenant_id: UUID, session_id: UUID, data: ResultIn
) -> Result:
    """Insert or replace the result for an exam session (re-scoring is idempotent)."""
    result = (
        await session.execute(
            select(Result).where(Result.session_id == session_id).with_for_update()
        )
    ).scalar_one_or_none()
    fields = {
        "exam_id": data.exam_id,
        "user_id": data.user_id,
        "paper_set_id": data.paper_set_id,
        "score": data.score,
        "max_score": data.max_score,
        "section_scores": [s.model_dump(mode="json") for s in data.section_scores],
        "status": data.status,
        "visible_to_candidate": data.visible_to_candidate,
        "scored_at": datetime.now(UTC),
    }
    rescored = result is not None
    if result is None:
        result = Result(tenant_id=tenant_id, session_id=session_id, **fields)
        session.add(result)
        await session.flush()
    else:
        for name, value in fields.items():
            setattr(result, name, value)
        await session.execute(delete(ResultItem).where(ResultItem.result_id == result.id))
    session.add_all(
        ResultItem(
            tenant_id=tenant_id,
            result_id=result.id,
            question_id=i.question_id,
            selected=sorted(i.selected),
            outcome=i.outcome,
            marks=i.marks,
        )
        for i in data.items
    )
    await session.flush()
    await audit_mod.record(
        session,
        audit_log,
        tenant_id=tenant_id,
        actor_user_id=None,
        action="result.rescored" if rescored else "result.recorded",
        target_type="exam_session",
        target_id=session_id,
        details={"status": data.status},
    )
    await emit(
        session,
        outbox,
        tenant_id=tenant_id,
        event_type="result.recorded",
        payload={
            "result_id": str(result.id),
            "session_id": str(session_id),
            "exam_id": str(data.exam_id),
            "user_id": str(data.user_id),
        },
    )
    return result


async def my_results(session: AsyncSession, user_id: UUID) -> Sequence[Result]:
    return (
        (
            await session.execute(
                select(Result)
                .where(Result.user_id == user_id, Result.visible_to_candidate.is_(True))
                .order_by(Result.scored_at.desc())
            )
        )
        .scalars()
        .all()
    )


async def my_result(session: AsyncSession, user_id: UUID, exam_id: UUID) -> Result:
    result = (
        await session.execute(
            select(Result).where(
                Result.user_id == user_id,
                Result.exam_id == exam_id,
                Result.visible_to_candidate.is_(True),
            )
        )
    ).scalar_one_or_none()
    if result is None:
        raise NotFound("No result yet")
    return result


async def list_results(
    session: AsyncSession, *, exam_id: UUID | None, limit: int, offset: int
) -> Sequence[Result]:
    query = select(Result).order_by(Result.scored_at.desc(), Result.id)
    if exam_id is not None:
        query = query.where(Result.exam_id == exam_id)
    return (await session.execute(query.limit(limit).offset(offset))).scalars().all()
