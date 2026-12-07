"""FastAPI dependencies for core-api: settings, shared objects and DB sessions.

`scope="function"` makes the session's commit run before the response is sent, so a failed
commit becomes an error response instead of a silently lost write.
"""

from collections.abc import AsyncIterator
from typing import Annotated

from fastapi import Depends, Request
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.config import Settings
from app.modules.identity.security import PasswordHasher
from oas_common.auth import TokenIssuer
from oas_common.auth.dependencies import CurrentPrincipal, require_roles
from oas_common.bundle_crypto import KeyWrapper
from oas_common.db import set_tenant
from oas_common.internal import InternalTenant
from oas_common.ratelimit import RateLimiter
from oas_common.storage import ObjectStore
from oas_common.tenancy import Principal


def get_settings(request: Request) -> Settings:
    settings: Settings = request.app.state.settings
    return settings


def get_issuer(request: Request) -> TokenIssuer:
    issuer: TokenIssuer = request.app.state.token_issuer
    return issuer


def get_hasher(request: Request) -> PasswordHasher:
    hasher: PasswordHasher = request.app.state.password_hasher
    return hasher


def get_rate_limiter(request: Request) -> RateLimiter:
    limiter: RateLimiter = request.app.state.rate_limiter
    return limiter


def get_store(request: Request) -> ObjectStore:
    store: ObjectStore = request.app.state.object_store
    return store


def get_key_wrapper(request: Request) -> KeyWrapper:
    wrapper: KeyWrapper = request.app.state.key_wrapper
    return wrapper


def _sessionmaker(request: Request) -> async_sessionmaker[AsyncSession]:
    factory: async_sessionmaker[AsyncSession] = request.app.state.sessionmaker
    return factory


async def tenant_session(
    request: Request, principal: CurrentPrincipal
) -> AsyncIterator[AsyncSession]:
    """One transaction per request with SET LOCAL app.tenant_id from the verified token."""
    async with _sessionmaker(request)() as session, session.begin():
        await set_tenant(session, principal.tenant_id)
        yield session


async def internal_tenant_session(
    request: Request, tenant_id: InternalTenant
) -> AsyncIterator[AsyncSession]:
    """Like tenant_session, for internal routes: the tenant comes from the calling service."""
    async with _sessionmaker(request)() as session, session.begin():
        await set_tenant(session, tenant_id)
        yield session


async def unscoped_session(request: Request) -> AsyncIterator[AsyncSession]:
    """A transaction with no tenant yet (login, refresh). RLS hides every tenant-owned row
    until the handler calls set_tenant()."""
    async with _sessionmaker(request)() as session, session.begin():
        yield session


AppSettings = Annotated[Settings, Depends(get_settings)]
Issuer = Annotated[TokenIssuer, Depends(get_issuer)]
Hasher = Annotated[PasswordHasher, Depends(get_hasher)]
Limiter = Annotated[RateLimiter, Depends(get_rate_limiter)]
Store = Annotated[ObjectStore, Depends(get_store)]
KeyWrap = Annotated[KeyWrapper, Depends(get_key_wrapper)]
InternalTenantDB = Annotated[AsyncSession, Depends(internal_tenant_session, scope="function")]
TenantDB = Annotated[AsyncSession, Depends(tenant_session, scope="function")]
UnscopedDB = Annotated[AsyncSession, Depends(unscoped_session, scope="function")]
Admin = Annotated[Principal, Depends(require_roles("admin"))]

__all__ = [
    "Admin",
    "AppSettings",
    "CurrentPrincipal",
    "Hasher",
    "InternalTenantDB",
    "Issuer",
    "KeyWrap",
    "Limiter",
    "Store",
    "TenantDB",
    "UnscopedDB",
]
