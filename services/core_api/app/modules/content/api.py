"""content REST API (/api/content/v1, staff only) and internal routes for exam-api and workers.

Candidates never call this API: they get questions only inside encrypted bundles, and never
answer keys.
"""

import base64
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request, Response, status

from app.deps import AppSettings, InternalTenantDB, KeyWrap, Store, TenantDB
from oas_common.auth.dependencies import require_roles
from oas_common.errors import BadRequest
from oas_common.internal import INTERNAL_PREFIX, require_internal
from oas_common.tenancy import Principal

from . import richtext, services
from .models import Question
from .schemas import (
    DeliveryItem,
    DeliverySection,
    DeliverySet,
    MediaOut,
    OptionOut,
    PaperDelivery,
    PaperIn,
    PaperOut,
    PaperSetOut,
    PaperStructure,
    PaperSummary,
    PublishRequest,
    QuestionIn,
    QuestionList,
    QuestionOut,
    QuestionStatus,
    QuestionSummary,
    ReviewDecision,
    ScoringItem,
    ScoringKey,
    SectionOut,
    SubjectIn,
    SubjectOut,
)

PREFIX = "/api/content/v1"
router = APIRouter(prefix=PREFIX, tags=["content"])
internal_router = APIRouter(
    prefix=f"{INTERNAL_PREFIX}/content",
    tags=["internal"],
    dependencies=[Depends(require_internal)],
    include_in_schema=False,
)

Staff = Annotated[Principal, Depends(require_roles("author", "reviewer", "admin"))]
Editor = Annotated[Principal, Depends(require_roles("author", "admin"))]
Reviewer = Annotated[Principal, Depends(require_roles("reviewer", "admin"))]


def _summary(q: Question) -> QuestionSummary:
    return QuestionSummary.model_validate(
        {
            "id": q.id,
            "subject_id": q.subject_id,
            "type": q.type,
            "locale": q.locale,
            "difficulty": q.difficulty,
            "tags": q.tags,
            "status": q.status,
            "preview": richtext.plain_text(q.body_json),
            "version": q.version,
            "created_by": q.created_by,
            "updated_at": q.updated_at,
        }
    )


def _question_out(view: services.QuestionView) -> QuestionOut:
    return QuestionOut.model_validate(
        {
            **_summary(view.question).model_dump(),
            "body": view.question.body_json,
            "options": [OptionOut(key=o.option_key, body=o.body_json) for o in view.options],
            "correct_keys": view.correct_keys,
            "review_note": view.question.review_note,
        }
    )


def _bundle_url(settings: AppSettings, path: str) -> str:
    return f"{settings.bundle_base_url.rstrip('/')}/{path}"


def _paper_out(view: services.PaperView, settings: AppSettings) -> PaperOut:
    return PaperOut(
        id=view.paper.id,
        title=view.paper.title,
        status=view.paper.status,  # type: ignore[arg-type]
        question_count=view.question_count,
        total_marks=view.total_marks,
        updated_at=view.paper.updated_at,
        published_at=view.paper.published_at,
        sections=[
            SectionOut(
                id=s.section.id,
                title=s.section.title,
                marks_correct=s.section.marks_correct,
                marks_wrong=s.section.marks_wrong,
                shuffle_questions=s.section.shuffle_questions,
                shuffle_options=s.section.shuffle_options,
                questions=[_summary(q) for q in s.questions],
            )
            for s in view.sections
        ],
        sets=[
            PaperSetOut(
                id=ps.id,
                label=ps.label,
                bundle_url=_bundle_url(settings, ps.bundle_path),
                bundle_bytes=ps.bundle_bytes,
            )
            for ps in view.sets
        ],
    )


# --- subjects ----------------------------------------------------------------------------


@router.get("/subjects", response_model=list[SubjectOut])
async def list_subjects(_staff: Staff, db: TenantDB) -> list[SubjectOut]:
    return [SubjectOut.model_validate(s) for s in await services.list_subjects(db)]


@router.post("/subjects", response_model=SubjectOut, status_code=status.HTTP_201_CREATED)
async def create_subject(body: SubjectIn, editor: Editor, db: TenantDB) -> SubjectOut:
    subject = await services.create_subject(db, tenant_id=editor.tenant_id, name=body.name)
    return SubjectOut.model_validate(subject)


# --- questions ---------------------------------------------------------------------------


@router.get("/questions", response_model=QuestionList)
async def list_questions(
    _staff: Staff,
    db: TenantDB,
    status_filter: Annotated[QuestionStatus | None, Query(alias="status")] = None,
    subject_id: UUID | None = None,
    tag: Annotated[str | None, Query(max_length=40)] = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> QuestionList:
    questions = await services.list_questions(
        db, status=status_filter, subject_id=subject_id, tag=tag, limit=limit, offset=offset
    )
    return QuestionList(items=[_summary(q) for q in questions], limit=limit, offset=offset)


@router.post("/questions", response_model=QuestionOut, status_code=status.HTTP_201_CREATED)
async def create_question(body: QuestionIn, editor: Editor, db: TenantDB) -> QuestionOut:
    view = await services.create_question(
        db, tenant_id=editor.tenant_id, actor_user_id=editor.user_id, data=body
    )
    return _question_out(view)


@router.get("/questions/{question_id}", response_model=QuestionOut)
async def get_question(question_id: UUID, _staff: Staff, db: TenantDB) -> QuestionOut:
    return _question_out(await services.get_question(db, question_id))


@router.put("/questions/{question_id}", response_model=QuestionOut)
async def update_question(
    question_id: UUID, body: QuestionIn, editor: Editor, db: TenantDB
) -> QuestionOut:
    view = await services.update_question(
        db,
        tenant_id=editor.tenant_id,
        actor_user_id=editor.user_id,
        question_id=question_id,
        data=body,
    )
    return _question_out(view)


@router.delete("/questions/{question_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_question(question_id: UUID, editor: Editor, db: TenantDB) -> Response:
    await services.delete_question(
        db, tenant_id=editor.tenant_id, actor_user_id=editor.user_id, question_id=question_id
    )
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/questions/{question_id}/submit", response_model=QuestionOut)
async def submit_question(question_id: UUID, editor: Editor, db: TenantDB) -> QuestionOut:
    view = await services.submit_for_review(
        db, tenant_id=editor.tenant_id, actor_user_id=editor.user_id, question_id=question_id
    )
    return _question_out(view)


@router.post("/questions/{question_id}/review", response_model=QuestionOut)
async def review_question(
    question_id: UUID, body: ReviewDecision, reviewer: Reviewer, db: TenantDB
) -> QuestionOut:
    view = await services.review_question(
        db,
        tenant_id=reviewer.tenant_id,
        actor_user_id=reviewer.user_id,
        question_id=question_id,
        approve=body.decision == "approve",
        note=body.note,
    )
    return _question_out(view)


# --- media -------------------------------------------------------------------------------


@router.post("/media", response_model=MediaOut, status_code=status.HTTP_201_CREATED)
async def upload_media(
    request: Request, editor: Editor, db: TenantDB, store: Store, settings: AppSettings
) -> MediaOut:
    """The request body is the raw image (no multipart). Its type is sniffed, not trusted."""
    limit = settings.media_max_bytes
    data = bytearray()
    async for chunk in request.stream():
        data.extend(chunk)
        if len(data) > limit:
            raise BadRequest(f"Images must be at most {limit // 1024} KB")
    media = await services.store_media(
        db,
        store,
        tenant_id=editor.tenant_id,
        actor_user_id=editor.user_id,
        data=bytes(data),
        max_bytes=limit,
    )
    return MediaOut(id=media.id, content_type=media.content_type, byte_size=media.byte_size)


@router.get("/media/{media_id}")
async def get_media(media_id: UUID, _staff: Staff, db: TenantDB, store: Store) -> Response:
    media = await services.get_media(db, media_id)
    obj = await store.get(store.settings.media_bucket, media.storage_key)
    return Response(
        obj.body,
        media_type=media.content_type,
        headers={
            "Cache-Control": "private, max-age=3600",
            "X-Content-Type-Options": "nosniff",
            "Content-Security-Policy": "sandbox; default-src 'none'",
        },
    )


# --- papers ------------------------------------------------------------------------------


@router.get("/papers", response_model=list[PaperSummary])
async def list_papers(
    _staff: Staff,
    db: TenantDB,
    settings: AppSettings,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> list[PaperSummary]:
    views = await services.list_papers(db, limit=limit, offset=offset)
    return [
        PaperSummary.model_validate(_paper_out(v, settings).model_dump(include=_SUMMARY_FIELDS))
        for v in views
    ]


_SUMMARY_FIELDS = set(PaperSummary.model_fields)


@router.post("/papers", response_model=PaperOut, status_code=status.HTTP_201_CREATED)
async def create_paper(
    body: PaperIn, editor: Editor, db: TenantDB, settings: AppSettings
) -> PaperOut:
    view = await services.create_paper(
        db, tenant_id=editor.tenant_id, actor_user_id=editor.user_id, title=body.title
    )
    return _paper_out(view, settings)


@router.get("/papers/{paper_id}", response_model=PaperOut)
async def get_paper(paper_id: UUID, _staff: Staff, db: TenantDB, settings: AppSettings) -> PaperOut:
    return _paper_out(await services.get_paper(db, paper_id), settings)


@router.put("/papers/{paper_id}", response_model=PaperOut)
async def update_paper(
    paper_id: UUID, body: PaperStructure, editor: Editor, db: TenantDB, settings: AppSettings
) -> PaperOut:
    view = await services.update_paper(
        db,
        tenant_id=editor.tenant_id,
        actor_user_id=editor.user_id,
        paper_id=paper_id,
        title=body.title,
        sections=body.sections,
    )
    return _paper_out(view, settings)


@router.post("/papers/{paper_id}/publish", response_model=PaperOut)
async def publish_paper(
    paper_id: UUID,
    body: PublishRequest,
    editor: Editor,
    db: TenantDB,
    store: Store,
    wrapper: KeyWrap,
    settings: AppSettings,
) -> PaperOut:
    view = await services.publish_paper(
        db,
        store,
        wrapper,
        tenant_id=editor.tenant_id,
        actor_user_id=editor.user_id,
        paper_id=paper_id,
        set_count=body.set_count,
    )
    return _paper_out(view, settings)


# --- internal ------------------------------------------------------------------------------


def _sections(view: services.PaperView) -> list[DeliverySection]:
    return [
        DeliverySection(
            id=s.section.id,
            title=s.section.title,
            marks_correct=s.section.marks_correct,
            marks_wrong=s.section.marks_wrong,
        )
        for s in view.sections
    ]


@internal_router.get("/papers/{paper_id}/delivery", response_model=PaperDelivery)
async def paper_delivery(
    paper_id: UUID, db: InternalTenantDB, settings: AppSettings
) -> PaperDelivery:
    """What exam-api needs to run an exam on this paper: sets, bundle URLs, wrapped keys and the
    valid option keys per question (for validating answers). No answer keys."""
    view = await services.get_paper(db, paper_id)
    if view.paper.status != "published":
        raise BadRequest("The paper is not published")
    items = await services.set_items(db, [s.id for s in view.sets])
    return PaperDelivery(
        paper_id=view.paper.id,
        title=view.paper.title,
        total_marks=view.total_marks,
        sections=_sections(view),
        sets=[
            DeliverySet(
                id=ps.id,
                label=ps.label,
                bundle_url=_bundle_url(settings, ps.bundle_path),
                bundle_sha256=ps.bundle_sha256,
                wrapped_key=base64.b64encode(ps.wrapped_key).decode(),
                items=[
                    DeliveryItem(
                        question_id=i.question_id,
                        section_id=i.section_id,
                        type=i.question_type,  # type: ignore[arg-type]
                        option_keys=sorted(i.option_order),
                    )
                    for i in items[ps.id]
                ],
            )
            for ps in view.sets
        ],
    )


@internal_router.get("/paper-sets/{paper_set_id}/scoring", response_model=ScoringKey)
async def scoring_key(paper_set_id: UUID, db: InternalTenantDB) -> ScoringKey:
    """The answer-key snapshot for scoring (workers only)."""
    paper_set = await services.get_paper_set(db, paper_set_id)
    view = await services.get_paper(db, paper_set.paper_id)
    items = (await services.set_items(db, [paper_set_id]))[paper_set_id]
    return ScoringKey(
        paper_set_id=paper_set_id,
        paper_id=paper_set.paper_id,
        sections=_sections(view),
        items=[
            ScoringItem(
                question_id=i.question_id,
                section_id=i.section_id,
                type=i.question_type,  # type: ignore[arg-type]
                correct_keys=list(i.correct_keys),
            )
            for i in items
        ],
    )
