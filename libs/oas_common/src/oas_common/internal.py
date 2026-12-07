"""Service-to-service calls on /internal/* routes.

Internal routes are never proxied to browsers (NGINX forwards only /api/ and /bundles/). Callers
present the deployment's shared internal token and name the tenant they act for; the handler
then runs under that tenant's RLS context like any other request.
"""

import hmac
from typing import Annotated
from uuid import UUID

from fastapi import Depends, Header, Request
from pydantic import SecretStr

from oas_common.errors import Forbidden

TOKEN_HEADER = "X-OAS-Internal-Token"
TENANT_HEADER = "X-OAS-Tenant-ID"
INTERNAL_PREFIX = "/internal/v1"


def internal_headers(token: SecretStr | str, tenant_id: UUID | None = None) -> dict[str, str]:
    value = token.get_secret_value() if isinstance(token, SecretStr) else token
    headers = {TOKEN_HEADER: value}
    if tenant_id is not None:
        headers[TENANT_HEADER] = str(tenant_id)
    return headers


async def require_internal(
    request: Request,
    x_oas_internal_token: Annotated[str | None, Header()] = None,
) -> None:
    """Reject the call unless it carries the configured internal token.

    With no token configured, internal routes are closed rather than open.
    """
    expected: SecretStr | None = request.app.state.settings.internal_token
    if expected is None or x_oas_internal_token is None:
        raise Forbidden("Internal route")
    if not hmac.compare_digest(expected.get_secret_value().encode(), x_oas_internal_token.encode()):
        raise Forbidden("Internal route")


async def internal_tenant(
    _auth: Annotated[None, Depends(require_internal)],
    x_oas_tenant_id: Annotated[UUID, Header()],
) -> UUID:
    return x_oas_tenant_id


InternalCaller = Annotated[None, Depends(require_internal)]
InternalTenant = Annotated[UUID, Depends(internal_tenant)]
