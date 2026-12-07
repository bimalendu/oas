"""core-api's internal content routes, as exam-api uses them (REST between modules)."""

from typing import Any
from uuid import UUID

import httpx
import structlog
from pydantic import SecretStr

from oas_common.errors import BadRequest, ServiceUnavailable
from oas_common.internal import internal_headers

log = structlog.get_logger(__name__)


class ContentClient:
    def __init__(self, http: httpx.AsyncClient, base_url: str, token: SecretStr | None) -> None:
        self._http = http
        self._base = base_url.rstrip("/")
        self._token = token

    async def paper_delivery(self, tenant_id: UUID, paper_id: UUID) -> dict[str, Any]:
        """Sets, bundle locations, wrapped keys and option keys of a published paper."""
        if self._token is None:
            raise ServiceUnavailable("Internal token not configured")
        try:
            response = await self._http.get(
                f"{self._base}/internal/v1/content/papers/{paper_id}/delivery",
                headers=internal_headers(self._token, tenant_id),
                timeout=10.0,
            )
        except httpx.HTTPError as exc:
            log.warning("content_unreachable", error=type(exc).__name__)
            raise ServiceUnavailable("Content service unreachable") from exc
        if response.status_code == 404:
            raise BadRequest("Unknown paper")
        if response.status_code == 400:
            raise BadRequest("The paper is not published")
        if response.status_code != 200:
            log.warning("content_error", status=response.status_code)
            raise ServiceUnavailable("Content service error")
        body: dict[str, Any] = response.json()
        return body
