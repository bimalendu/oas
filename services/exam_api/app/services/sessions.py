"""Exam sessions: start, autosave, heartbeat, state, events, submit, and the deadline sweeper.

Time rules (the server owns the deadline):
- server_deadline = min(start + duration, window end). Clients display it; they never set it.
- An answer counts if the candidate gave it by the deadline: its client_ts (which the client
  sends in server time, corrected for clock skew) is at most deadline + CLOCK_TOLERANCE.
  Answers given later are rejected, and the session is flagged.
- Answers may arrive late (after an offline spell). Until close_at (deadline + the exam's
  offline grace) that is normal; after it they are still applied, but the session is flagged
  for review and re-scored.
- Autosave is idempotent: an upsert applies only when client_seq exceeds the stored one.
"""

import base64
import enum
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from uuid import UUID, uuid4

import structlog
from redis.asyncio import Redis
from redis.exceptions import RedisError
from sqlalchemy import select, text
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from oas_common.bundle_crypto import KeyWrapper
from oas_common.db import set_tenant
from oas_common.errors import BadRequest, Conflict, NotFound
from oas_common.outbox import emit

from ..models import INTEGRITY_EVENTS, Enrolment, Exam, ExamPaperSet, Response, Session
from ..models import SessionEvent, outbox
from ..schemas import AnswerIn, EventIn, ExamRules

log = structlog.get_logger(__name__)

CLOCK_TOLERANCE = timedelta(seconds=5)
BUNDLE_KEY_PREFIX = "oas:bundle-key:"


# --- helpers -------------------------------------------------------------------------------


def rules_of(exam: Exam) -> ExamRules:
    return ExamRules.model_validate(exam.rules)


def _flag(session: Session, reason: str) -> None:
    session.needs_review = True
    if reason not in session.review_reasons:
        session.review_reasons = [*session.review_reasons, reason]


def _event(
    session: Session, type_: str, now: datetime, duration_ms: int | None = None
) -> SessionEvent:
    return SessionEvent(
        tenant_id=session.tenant_id,
        session_id=session.id,
        client_event_id=uuid4(),
        type=type_,
        client_ts=now,
        duration_ms=duration_ms,
    )


async def _emit_submitted(db: AsyncSession, session: Session) -> None:
    await emit(
        db,
        outbox,
        tenant_id=session.tenant_id,
        event_type="session.submitted",
        payload={
            "session_id": str(session.id),
            "exam_id": str(session.exam_id),
            "user_id": str(session.user_id),
            "paper_set_id": str(session.paper_set_id),
        },
    )


async def own_session(
    db: AsyncSession, session_id: UUID, user_id: UUID, *, lock: bool = False
) -> Session:
    """The caller's own session; anyone else's is reported as missing."""
    session = await db.get(Session, session_id, with_for_update=lock)
    if session is None or session.user_id != user_id:
        raise NotFound("Session not found")
    return session


# Paper set items never change once an exam exists, so they are cached per process.
_items_cache: dict[tuple[UUID, UUID], dict[UUID, tuple[str, frozenset[str]]]] = {}


async def _items(
    db: AsyncSession, exam_id: UUID, paper_set_id: UUID
) -> dict[UUID, tuple[str, frozenset[str]]]:
    key = (exam_id, paper_set_id)
    if key not in _items_cache:
        eps = await db.get(ExamPaperSet, (exam_id, paper_set_id))
        if eps is None:
            raise NotFound("Paper set not found")
        _items_cache[key] = {
            UUID(i["question_id"]): (i["type"], frozenset(i["option_keys"])) for i in eps.items
        }
    return _items_cache[key]


async def bundle_key(valkey: Redis, wrapper: KeyWrapper, eps: ExamPaperSet, ttl: int) -> bytes:
    """The bundle key, from Valkey when cached (the hot path for 7,000 starts)."""
    cache_key = f"{BUNDLE_KEY_PREFIX}{eps.paper_set_id}"
    try:
        cached = await valkey.get(cache_key)
        if isinstance(cached, bytes) and len(cached) == 32:
            return cached
    except RedisError:
        log.warning("valkey_unavailable", op="bundle_key_get")
    key = wrapper.unwrap(eps.wrapped_key, eps.paper_set_id)
    try:
        await valkey.set(cache_key, key, ex=ttl)
    except RedisError:
        log.warning("valkey_unavailable", op="bundle_key_set")
    return key


# --- start ---------------------------------------------------------------------------------


class StartOutcome(enum.Enum):
    STARTED = "started"
    RESUMED = "resumed"
    DEVICE_APPROVAL_REQUIRED = "device_approval_required"


@dataclass(frozen=True, slots=True)
class StartResult:
    outcome: StartOutcome
    session: Session
    exam: Exam
    paper_set: ExamPaperSet | None = None
    key: bytes | None = None


async def start(
    db: AsyncSession,
    valkey: Redis,
    wrapper: KeyWrapper,
    *,
    tenant_id: UUID,
    user_id: UUID,
    exam_id: UUID,
    device_id: UUID,
    now: datetime,
    key_ttl: int,
) -> StartResult:
    enrolment = (
        await db.execute(
            select(Enrolment).where(Enrolment.exam_id == exam_id, Enrolment.user_id == user_id)
        )
    ).scalar_one_or_none()
    if enrolment is None:
        raise NotFound("You are not enrolled in this exam")
    exam = await db.get(Exam, exam_id)
    assert exam is not None  # enrolments cascade with their exam
    if now < exam.window_start:
        raise Conflict("The exam has not opened yet", code="exam_not_open")

    session = (
        await db.execute(
            select(Session).where(Session.enrolment_id == enrolment.id).with_for_update()
        )
    ).scalar_one_or_none()
    outcome = StartOutcome.RESUMED
    if session is not None:
        if session.status == "active" and now > session.close_at:
            await _close(db, session, now, reason="timeout")
        if session.status == "submitted":
            raise Conflict("You have already submitted this exam", code="already_submitted")
        if session.device_id != device_id:
            if rules_of(exam).device_switch_requires_approval:
                if session.pending_device_id != device_id:
                    session.pending_device_id = device_id
                    db.add(_event(session, "device_switch_requested", now))
                    await db.flush()
                return StartResult(StartOutcome.DEVICE_APPROVAL_REQUIRED, session, exam)
            session.device_id = device_id
            db.add(_event(session, "device_switch", now))
    else:
        if now >= exam.window_end:
            raise Conflict("The exam window has closed", code="exam_closed")
        deadline = min(now + timedelta(seconds=exam.duration_seconds), exam.window_end)
        session = Session(
            tenant_id=tenant_id,
            exam_id=exam_id,
            enrolment_id=enrolment.id,
            user_id=user_id,
            paper_set_id=enrolment.paper_set_id,
            started_at=now,
            server_deadline=deadline,
            close_at=deadline + timedelta(seconds=exam.offline_grace_seconds),
            device_id=device_id,
            review_reasons=[],
            last_seen_at=now,
        )
        db.add(session)
        outcome = StartOutcome.STARTED
    session.last_seen_at = now
    await db.flush()
    eps = await db.get(ExamPaperSet, (exam_id, session.paper_set_id))
    assert eps is not None
    key = await bundle_key(valkey, wrapper, eps, key_ttl)
    return StartResult(outcome, session, exam, eps, key)


def encode_key(key: bytes) -> str:
    return base64.b64encode(key).decode()


# --- autosave ------------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class AutosaveResult:
    session: Session
    accepted: list[UUID]
    rejected: list[UUID]


async def autosave(
    db: AsyncSession,
    *,
    session_id: UUID,
    user_id: UUID,
    answers: Sequence[AnswerIn],
    now: datetime,
) -> AutosaveResult:
    session = await own_session(db, session_id, user_id, lock=True)
    items = await _items(db, session.exam_id, session.paper_set_id)
    for a in answers:
        item = items.get(a.question_id)
        if item is None:
            raise BadRequest("An answer refers to a question that isn't in this paper")
        q_type, keys = item
        if not set(a.selected) <= keys or (q_type == "single" and len(a.selected) > 1):
            raise BadRequest("An answer selects options the question doesn't have")

    # Within a batch, only the highest seq per question matters.
    latest: dict[UUID, AnswerIn] = {}
    for a in answers:
        if a.question_id not in latest or a.client_seq > latest[a.question_id].client_seq:
            latest[a.question_id] = a

    cutoff = session.server_deadline + CLOCK_TOLERANCE
    accepted = [a for a in latest.values() if a.client_ts <= cutoff]
    rejected = [a.question_id for a in latest.values() if a.client_ts > cutoff]
    if rejected:
        _flag(session, "answer_after_deadline")

    if accepted:
        rows = pg_insert(Response).values(
            [
                {
                    "tenant_id": session.tenant_id,
                    "session_id": session.id,
                    "question_id": a.question_id,
                    "selected": sorted(set(a.selected)),
                    "client_seq": a.client_seq,
                    "client_ts": a.client_ts,
                    "received_at": now,
                }
                for a in accepted
            ]
        )
        upsert = rows.on_conflict_do_update(
            index_elements=[Response.session_id, Response.question_id],
            set_={
                "selected": rows.excluded.selected,
                "client_seq": rows.excluded.client_seq,
                "client_ts": rows.excluded.client_ts,
                "received_at": rows.excluded.received_at,
            },
            # The idempotency rule: only a higher client_seq replaces what is stored.
            where=Response.client_seq < rows.excluded.client_seq,
        ).returning(Response.question_id)
        applied = (await db.execute(upsert)).scalars().all()
        late = now > session.close_at or session.status == "submitted"
        if applied and late:
            _flag(session, "late_sync")
            db.add(_event(session, "late_sync", now))
            if session.status == "submitted":
                await _emit_submitted(db, session)  # re-score with the late answers

    session.last_seen_at = now
    await db.flush()
    return AutosaveResult(session, [a.question_id for a in accepted], rejected)


# --- heartbeat, state, events --------------------------------------------------------------


async def heartbeat(db: AsyncSession, *, session_id: UUID, user_id: UUID, now: datetime) -> Session:
    session = await own_session(db, session_id, user_id, lock=True)
    session.last_seen_at = now
    await db.flush()
    return session


async def state(
    db: AsyncSession, *, session_id: UUID, user_id: UUID
) -> tuple[Session, Sequence[Response]]:
    session = await own_session(db, session_id, user_id)
    responses = (
        (await db.execute(select(Response).where(Response.session_id == session_id)))
        .scalars()
        .all()
    )
    return session, responses


async def record_events(
    db: AsyncSession,
    *,
    session_id: UUID,
    user_id: UUID,
    events: Sequence[EventIn],
    now: datetime,
) -> tuple[Session, int]:
    """Integrity events (if the exam logs them) and offline spells. Retries are deduplicated
    on the client's event id. When offline time doesn't count, it extends the deadline."""
    session = await own_session(db, session_id, user_id, lock=True)
    exam = await db.get(Exam, session.exam_id)
    assert exam is not None
    rules = rules_of(exam)
    wanted = [e for e in events if rules.integrity_log or e.type not in INTEGRITY_EVENTS]
    if not wanted:
        return session, 0
    stmt = (
        pg_insert(SessionEvent)
        .values(
            [
                {
                    "id": uuid4(),
                    "tenant_id": session.tenant_id,
                    "session_id": session.id,
                    "client_event_id": e.id,
                    "type": e.type,
                    "client_ts": e.client_ts,
                    "duration_ms": e.duration_ms,
                    "received_at": now,
                }
                for e in wanted
            ]
        )
        .on_conflict_do_nothing(
            index_elements=[SessionEvent.session_id, SessionEvent.client_event_id]
        )
        .returning(SessionEvent.type, SessionEvent.duration_ms)
    )
    inserted = (await db.execute(stmt)).all()
    offline_ms = sum(d or 0 for t, d in inserted if t == "offline")
    if offline_ms:
        session.offline_ms = session.offline_ms + offline_ms
        if not rules.offline_time_counts and session.status == "active":
            extended = min(
                session.server_deadline + timedelta(milliseconds=offline_ms), exam.window_end
            )
            if extended > session.server_deadline:
                session.close_at = session.close_at + (extended - session.server_deadline)
                session.server_deadline = extended
    await db.flush()
    return session, len(inserted)


# --- submit and the sweeper ----------------------------------------------------------------


async def _close(db: AsyncSession, session: Session, now: datetime, *, reason: str) -> None:
    session.status = "submitted"
    session.submitted_at = now
    session.submit_reason = reason
    await db.flush()
    await _emit_submitted(db, session)


async def submit(
    db: AsyncSession, *, session_id: UUID, user_id: UUID, client_ts: datetime, now: datetime
) -> Session:
    """Idempotent. A submit that arrives after close_at is accepted, and flagged for review
    unless the candidate pressed submit in time (an offline submit syncing later)."""
    session = await own_session(db, session_id, user_id, lock=True)
    if session.status == "submitted":
        return session
    reason = "candidate"
    if now > session.close_at:
        reason = "late"
        if client_ts > session.close_at:
            _flag(session, "submitted_after_close")
        else:
            _flag(session, "late_sync")
    await _close(db, session, now, reason=reason)
    return session


async def close_expired(
    sessionmaker: async_sessionmaker[AsyncSession], *, now: datetime, limit: int = 500
) -> int:
    """Submit every active session past its close_at, across tenants (one transaction per
    session, under that session's tenant)."""
    async with sessionmaker() as db, db.begin():
        rows = (
            await db.execute(
                text("SELECT tenant_id, id FROM exam.expired_sessions(:now, :limit)"),
                {"now": now, "limit": limit},
            )
        ).all()
    closed = 0
    for tenant_id, session_id in rows:
        async with sessionmaker() as db, db.begin():
            await set_tenant(db, tenant_id)
            session = await db.get(Session, session_id, with_for_update=True)
            if session is not None and session.status == "active" and session.close_at < now:
                await _close(db, session, now, reason="timeout")
                closed += 1
    return closed


async def scoring_data(
    db: AsyncSession, session_id: UUID
) -> tuple[Session, Exam, Sequence[Response]]:
    session = await db.get(Session, session_id)
    if session is None:
        raise NotFound("Session not found")
    exam = await db.get(Exam, session.exam_id)
    assert exam is not None
    responses = (
        (await db.execute(select(Response).where(Response.session_id == session_id)))
        .scalars()
        .all()
    )
    return session, exam, responses
