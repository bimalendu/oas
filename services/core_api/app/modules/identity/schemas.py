"""Request and response schemas for the identity API."""

import re
from datetime import datetime
from typing import Annotated, Literal
from uuid import UUID

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, StringConstraints

RoleCode = Literal["admin", "author", "reviewer", "candidate"]
ConsentPurpose = Literal[
    "results_storage", "results_email", "proctoring_camera", "proctoring_microphone"
]
FiduciaryRole = Literal["institution", "forkics"]

_EMAIL = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


def _normalise_email(value: str) -> str:
    value = value.strip().lower()
    if not _EMAIL.match(value):
        raise ValueError("not a valid email address")
    return value


Email = Annotated[str, StringConstraints(max_length=254), AfterValidator(_normalise_email)]
_SLUG = re.compile(r"^[a-z0-9][a-z0-9-]{1,62}$")


def _normalise_slug(value: str) -> str:
    value = value.strip().lower()
    if not _SLUG.match(value):
        raise ValueError("must be 2-63 lowercase letters, digits or hyphens")
    return value


TenantSlug = Annotated[str, StringConstraints(max_length=100), AfterValidator(_normalise_slug)]
# Login accepts any length up to the cap so old passwords keep working if policy changes.
LoginPassword = Annotated[str, StringConstraints(min_length=1, max_length=1024)]
NewPassword = Annotated[str, StringConstraints(min_length=12, max_length=1024)]
FullName = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]


class _Model(BaseModel):
    model_config = ConfigDict(extra="forbid")


class LoginRequest(_Model):
    tenant: TenantSlug
    email: Email
    password: LoginPassword


class TokenResponse(_Model):
    access_token: str
    token_type: Literal["Bearer"] = "Bearer"
    expires_in: int


class TenantOut(_Model):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    slug: str
    name: str
    fiduciary_role: FiduciaryRole


class RoleOut(_Model):
    model_config = ConfigDict(from_attributes=True)

    code: RoleCode
    description: str


class UserOut(_Model):
    id: UUID
    email: str
    full_name: str
    status: Literal["active", "disabled"]
    roles: list[RoleCode]
    created_at: datetime


class MeOut(UserOut):
    tenant: TenantOut


class UserCreate(_Model):
    email: Email
    full_name: FullName
    password: NewPassword
    roles: list[RoleCode] = Field(min_length=1, max_length=4)


class UserList(_Model):
    items: list[UserOut]
    limit: int
    offset: int


class RolesUpdate(_Model):
    roles: list[RoleCode] = Field(max_length=4)


class ConsentGrant(_Model):
    purpose: ConsentPurpose
    version: Annotated[str, StringConstraints(pattern=r"^[A-Za-z0-9._-]{1,32}$")]


class ConsentOut(_Model):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    purpose: ConsentPurpose
    version: str
    granted_at: datetime
    revoked_at: datetime | None
