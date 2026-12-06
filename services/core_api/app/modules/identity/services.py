"""identity business logic. Every function runs inside a transaction whose tenant is already
set (SET LOCAL app.tenant_id), so RLS scopes every statement; tenant_id arguments are only
used to fill columns on insert."""

import enum
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import delete, func, select, text, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from oas_common.db import set_tenant
from oas_common.errors import Conflict, NotFound
from oas_common.outbox import emit

from .models import AuditLog, Consent, RefreshToken, Role, Tenant, User, UserRole, outbox
from .security import PasswordHasher, hash_secret, new_secret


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
    details: Mapping[str, Any] | None = None,
) -> None:
    """Append to the audit log. `details` must hold ids and codes only, never PII."""
    session.add(
        AuditLog(
            tenant_id=tenant_id,
            actor_user_id=actor_user_id,
            action=action,
            target_type=target_type,
            target_id=target_id,
            details=dict(details or {}),
        )
    )
    await session.flush()


# --- tenants -----------------------------------------------------------------------------


async def resolve_tenant_id(session: AsyncSession, slug: str) -> UUID | None:
    """Slug -> id for an active tenant, before any tenant context exists (SECURITY DEFINER)."""
    result = await session.execute(
        text("SELECT identity.tenant_id_for_slug(:slug)"), {"slug": slug}
    )
    value = result.scalar_one_or_none()
    return value if isinstance(value, UUID) else None


async def get_current_tenant(session: AsyncSession) -> Tenant:
    tenant = (await session.execute(select(Tenant))).scalar_one_or_none()
    if tenant is None:
        raise NotFound("Tenant not found")
    return tenant


async def create_tenant(
    session: AsyncSession,
    hasher: PasswordHasher,
    *,
    slug: str,
    name: str,
    fiduciary_role: str,
    admin_email: str,
    admin_full_name: str,
    admin_password: str,
) -> tuple[Tenant, User]:
    """Create a tenant and its first admin. Runs under the new tenant's own RLS context."""
    tenant_id = uuid4()
    await set_tenant(session, tenant_id)
    tenant = Tenant(id=tenant_id, slug=slug, name=name, fiduciary_role=fiduciary_role)
    session.add(tenant)
    try:
        async with session.begin_nested():
            await session.flush()
    except IntegrityError as exc:
        raise Conflict("Tenant slug already in use") from exc
    await audit(
        session,
        tenant_id=tenant_id,
        actor_user_id=None,
        action="tenant.created",
        target_type="tenant",
        target_id=tenant_id,
    )
    await emit(
        session,
        outbox,
        tenant_id=tenant_id,
        event_type="tenant.created",
        payload={"tenant_id": str(tenant_id)},
    )
    admin = await create_user(
        session,
        hasher,
        tenant_id=tenant_id,
        actor_user_id=None,
        email=admin_email,
        full_name=admin_full_name,
        password=admin_password,
        roles=["admin"],
    )
    return tenant, admin


# --- users and roles ---------------------------------------------------------------------


async def roles_for(session: AsyncSession, user_ids: Sequence[UUID]) -> dict[UUID, list[str]]:
    roles: dict[UUID, list[str]] = {uid: [] for uid in user_ids}
    if not user_ids:
        return roles
    rows = await session.execute(
        select(UserRole.user_id, UserRole.role_code)
        .where(UserRole.user_id.in_(user_ids))
        .order_by(UserRole.role_code)
    )
    for user_id, code in rows:
        roles[user_id].append(code)
    return roles


async def get_user(session: AsyncSession, user_id: UUID) -> User:
    user = await session.get(User, user_id)
    if user is None:
        raise NotFound("User not found")
    return user


async def list_users(session: AsyncSession, *, limit: int, offset: int) -> Sequence[User]:
    result = await session.execute(
        select(User).order_by(User.created_at, User.id).limit(limit).offset(offset)
    )
    return result.scalars().all()


async def list_roles(session: AsyncSession) -> Sequence[Role]:
    return (await session.execute(select(Role).order_by(Role.code))).scalars().all()


async def create_user(
    session: AsyncSession,
    hasher: PasswordHasher,
    *,
    tenant_id: UUID,
    actor_user_id: UUID | None,
    email: str,
    full_name: str,
    password: str,
    roles: Iterable[str],
) -> User:
    role_codes = sorted(set(roles))
    user = User(
        tenant_id=tenant_id,
        email=email,
        full_name=full_name,
        password_hash=await hasher.hash_async(password),
    )
    session.add(user)
    try:
        async with session.begin_nested():
            await session.flush()
    except IntegrityError as exc:
        raise Conflict("A user with this email already exists") from exc
    for code in role_codes:
        session.add(UserRole(tenant_id=tenant_id, user_id=user.id, role_code=code))
    await session.flush()
    await session.refresh(user)
    await audit(
        session,
        tenant_id=tenant_id,
        actor_user_id=actor_user_id,
        action="user.created",
        target_type="user",
        target_id=user.id,
        details={"roles": role_codes},
    )
    await emit(
        session,
        outbox,
        tenant_id=tenant_id,
        event_type="user.created",
        payload={"user_id": str(user.id), "roles": role_codes},
    )
    return user


async def set_user_roles(
    session: AsyncSession,
    *,
    tenant_id: UUID,
    actor_user_id: UUID,
    user_id: UUID,
    roles: Iterable[str],
) -> list[str]:
    await get_user(session, user_id)
    new_roles = sorted(set(roles))
    if user_id == actor_user_id and "admin" not in new_roles:
        raise Conflict("You cannot remove your own admin role")
    current = (await roles_for(session, [user_id]))[user_id]
    if current == new_roles:
        return current
    await session.execute(delete(UserRole).where(UserRole.user_id == user_id))
    for code in new_roles:
        session.add(UserRole(tenant_id=tenant_id, user_id=user_id, role_code=code))
    await session.execute(update(User).where(User.id == user_id).values(updated_at=func.now()))
    await session.flush()
    await audit(
        session,
        tenant_id=tenant_id,
        actor_user_id=actor_user_id,
        action="user.roles_changed",
        target_type="user",
        target_id=user_id,
        details={"from": current, "to": new_roles},
    )
    await emit(
        session,
        outbox,
        tenant_id=tenant_id,
        event_type="user.roles_changed",
        payload={"user_id": str(user_id), "roles": new_roles},
    )
    return new_roles


async def authenticate(
    session: AsyncSession, hasher: PasswordHasher, *, email: str, password: str
) -> User | None:
    user = (await session.execute(select(User).where(User.email == email))).scalar_one_or_none()
    # Always run one Argon2 verification so timing doesn't reveal whether the email exists.
    ok = await hasher.verify_async(password, user.password_hash if user else None)
    if user is None or not ok or user.status != "active":
        return None
    return user


# --- refresh tokens ----------------------------------------------------------------------


async def issue_refresh_token(
    session: AsyncSession,
    *,
    tenant_id: UUID,
    user_id: UUID,
    ttl: timedelta,
    family_id: UUID | None = None,
) -> str:
    secret = new_secret()
    session.add(
        RefreshToken(
            tenant_id=tenant_id,
            user_id=user_id,
            family_id=family_id or uuid4(),
            token_hash=hash_secret(secret),
            expires_at=_now() + ttl,
        )
    )
    await session.flush()
    return secret


class RefreshOutcome(enum.Enum):
    ROTATED = "rotated"
    INVALID = "invalid"
    REUSED = "reused"


@dataclass(frozen=True, slots=True)
class RefreshResult:
    outcome: RefreshOutcome
    user: User | None = None
    secret: str | None = None


async def rotate_refresh_token(
    session: AsyncSession, *, tenant_id: UUID, secret: str, ttl: timedelta
) -> RefreshResult:
    """Exchange a refresh token for a new one in the same family. Presenting a token that was
    already rotated means it leaked: the whole family is revoked."""
    token = (
        await session.execute(
            select(RefreshToken)
            .where(RefreshToken.token_hash == hash_secret(secret))
            .with_for_update()
        )
    ).scalar_one_or_none()
    if token is None:
        return RefreshResult(RefreshOutcome.INVALID)
    if token.rotated_at is not None or token.revoked_at is not None:
        if token.rotated_at is not None and token.revoked_at is None:
            await revoke_family(session, token.family_id)
            await audit(
                session,
                tenant_id=tenant_id,
                actor_user_id=token.user_id,
                action="auth.refresh_token_reused",
                target_type="user",
                target_id=token.user_id,
            )
            return RefreshResult(RefreshOutcome.REUSED)
        return RefreshResult(RefreshOutcome.INVALID)
    if token.expires_at <= _now():
        return RefreshResult(RefreshOutcome.INVALID)
    user = await session.get(User, token.user_id)
    if user is None or user.status != "active":
        await revoke_family(session, token.family_id)
        return RefreshResult(RefreshOutcome.INVALID)

    token.rotated_at = _now()
    new = await issue_refresh_token(
        session, tenant_id=tenant_id, user_id=user.id, ttl=ttl, family_id=token.family_id
    )
    return RefreshResult(RefreshOutcome.ROTATED, user=user, secret=new)


async def revoke_family(session: AsyncSession, family_id: UUID) -> None:
    await session.execute(
        update(RefreshToken)
        .where(RefreshToken.family_id == family_id, RefreshToken.revoked_at.is_(None))
        .values(revoked_at=func.now())
    )


async def revoke_by_secret(session: AsyncSession, secret: str) -> None:
    family_id = (
        await session.execute(
            select(RefreshToken.family_id).where(RefreshToken.token_hash == hash_secret(secret))
        )
    ).scalar_one_or_none()
    if family_id is not None:
        await revoke_family(session, family_id)


# --- consents ----------------------------------------------------------------------------


async def list_consents(session: AsyncSession, user_id: UUID) -> Sequence[Consent]:
    result = await session.execute(
        select(Consent)
        .where(Consent.user_id == user_id)
        .order_by(Consent.purpose, Consent.granted_at.desc())
    )
    return result.scalars().all()


async def _active_consent(session: AsyncSession, user_id: UUID, purpose: str) -> Consent | None:
    result = await session.execute(
        select(Consent)
        .where(
            Consent.user_id == user_id,
            Consent.purpose == purpose,
            Consent.revoked_at.is_(None),
        )
        .with_for_update()
    )
    return result.scalar_one_or_none()


async def grant_consent(
    session: AsyncSession, *, tenant_id: UUID, user_id: UUID, purpose: str, version: str
) -> Consent:
    """Idempotent for the same version; granting a new version supersedes the old record."""
    active = await _active_consent(session, user_id, purpose)
    if active is not None and active.version == version:
        return active
    if active is not None:
        active.revoked_at = _now()
        await session.flush()
    consent = Consent(tenant_id=tenant_id, user_id=user_id, purpose=purpose, version=version)
    session.add(consent)
    await session.flush()
    await session.refresh(consent)
    details = {"purpose": purpose, "version": version}
    await audit(
        session,
        tenant_id=tenant_id,
        actor_user_id=user_id,
        action="consent.granted",
        target_type="user",
        target_id=user_id,
        details=details,
    )
    await emit(
        session,
        outbox,
        tenant_id=tenant_id,
        event_type="consent.granted",
        payload={"user_id": str(user_id), **details},
    )
    return consent


async def withdraw_consent(
    session: AsyncSession, *, tenant_id: UUID, user_id: UUID, purpose: str
) -> Consent:
    """Withdrawal is as easy as granting. Phase 3 consumes consent.withdrawn to erase data."""
    active = await _active_consent(session, user_id, purpose)
    if active is None:
        raise NotFound("No active consent for this purpose")
    active.revoked_at = _now()
    await session.flush()
    details = {"purpose": purpose, "version": active.version}
    await audit(
        session,
        tenant_id=tenant_id,
        actor_user_id=user_id,
        action="consent.withdrawn",
        target_type="user",
        target_id=user_id,
        details=details,
    )
    await emit(
        session,
        outbox,
        tenant_id=tenant_id,
        event_type="consent.withdrawn",
        payload={"user_id": str(user_id), **details},
    )
    return active
