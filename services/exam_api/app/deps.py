"""FastAPI dependencies for exam-api."""

from collections.abc import AsyncIterator, Callable
from datetime import datetime
from typing import Annotated

from fastapi import Depends, Request
from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.config import Settings
from app.services.content_client import ContentClient
from oas_common.auth.dependencies import CurrentPrincipal, require_roles
from oas_common.bundle_crypto import KeyWrapper
from oas_common.db import set_tenant
from oas_common.internal import InternalTenant
from oas_common.tenancy import Principal


def get_settings(request: Request) -> Settings:
    settings: Settings = request.app.state.settings
    return settings


def get_now(request: Request) -> datetime:
    """The server's clock (replaceable in tests)."""
    clock: Callable[[], datetime] = request.app.state.clock
    return clock()


def get_valkey(request: Request) -> Redis:
    valkey: Redis = request.app.state.valkey
    return valkey


def get_key_wrapper(request: Request) -> KeyWrapper:
    wrapper: KeyWrapper = request.app.state.key_wrapper
    return wrapper


def get_content(request: Request) -> ContentClient:
    content: ContentClient = request.app.state.content_client
    return content


def get_sessionmaker(request: Request) -> async_sessionmaker[AsyncSession]:
    factory: async_sessionmaker[AsyncSession] = request.app.state.sessionmaker
    return factory


async def tenant_session(
    request: Request, principal: CurrentPrincipal
) -> AsyncIterator[AsyncSession]:
    async with get_sessionmaker(request)() as session, session.begin():
        await set_tenant(session, principal.tenant_id)
        yield session


async def internal_tenant_session(
    request: Request, tenant_id: InternalTenant
) -> AsyncIterator[AsyncSession]:
    async with get_sessionmaker(request)() as session, session.begin():
        await set_tenant(session, tenant_id)
        yield session


AppSettings = Annotated[Settings, Depends(get_settings)]
Now = Annotated[datetime, Depends(get_now)]
Valkey = Annotated[Redis, Depends(get_valkey)]
KeyWrap = Annotated[KeyWrapper, Depends(get_key_wrapper)]
Content = Annotated[ContentClient, Depends(get_content)]
Sessionmaker = Annotated[async_sessionmaker[AsyncSession], Depends(get_sessionmaker)]
TenantDB = Annotated[AsyncSession, Depends(tenant_session, scope="function")]
InternalTenantDB = Annotated[AsyncSession, Depends(internal_tenant_session, scope="function")]
Admin = Annotated[Principal, Depends(require_roles("admin"))]
Candidate = Annotated[Principal, Depends(require_roles("candidate"))]
