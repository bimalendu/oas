"""results REST API (/api/results/v1) and the internal route the scoring worker writes to."""

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Query, status

from app.deps import Admin, CurrentPrincipal, InternalTenantDB, TenantDB
from oas_common.internal import INTERNAL_PREFIX, InternalTenant, require_internal

from . import services
from .models import Result
from .schemas import MyResult, ResultIn, ResultList, ResultRow

PREFIX = "/api/results/v1"
router = APIRouter(prefix=PREFIX, tags=["results"])
internal_router = APIRouter(
    prefix=f"{INTERNAL_PREFIX}/results",
    tags=["internal"],
    dependencies=[Depends(require_internal)],
    include_in_schema=False,
)


def _mine(r: Result) -> MyResult:
    return MyResult.model_validate(
        {
            "exam_id": r.exam_id,
            "score": r.score,
            "max_score": r.max_score,
            "section_scores": r.section_scores,
            "status": r.status,
            "scored_at": r.scored_at,
        }
    )


def _row(r: Result) -> ResultRow:
    return ResultRow.model_validate(
        {
            **_mine(r).model_dump(),
            "session_id": r.session_id,
            "user_id": r.user_id,
            "paper_set_id": r.paper_set_id,
        }
    )


@router.get("/me/results", response_model=list[MyResult])
async def my_results(principal: CurrentPrincipal, db: TenantDB) -> list[MyResult]:
    return [_mine(r) for r in await services.my_results(db, principal.user_id)]


@router.get("/me/results/{exam_id}", response_model=MyResult)
async def my_result(exam_id: UUID, principal: CurrentPrincipal, db: TenantDB) -> MyResult:
    return _mine(await services.my_result(db, principal.user_id, exam_id))


@router.get("/results", response_model=ResultList)
async def list_results(
    _admin: Admin,
    db: TenantDB,
    exam_id: UUID | None = None,
    limit: Annotated[int, Query(ge=1, le=1000)] = 200,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> ResultList:
    rows = await services.list_results(db, exam_id=exam_id, limit=limit, offset=offset)
    return ResultList(items=[_row(r) for r in rows], limit=limit, offset=offset)


@internal_router.put("/sessions/{session_id}", status_code=status.HTTP_204_NO_CONTENT)
async def record_result(
    session_id: UUID, body: ResultIn, tenant_id: InternalTenant, db: InternalTenantDB
) -> None:
    await services.record_result(db, tenant_id=tenant_id, session_id=session_id, data=body)
