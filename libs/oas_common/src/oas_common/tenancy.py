"""The authenticated caller, as established from a verified access token."""

from dataclasses import dataclass
from uuid import UUID


@dataclass(frozen=True, slots=True)
class Principal:
    user_id: UUID
    tenant_id: UUID
    roles: frozenset[str]

    def has_any_role(self, *roles: str) -> bool:
        return not self.roles.isdisjoint(roles)
