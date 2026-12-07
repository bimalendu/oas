"""Request and response schemas for the identity API."""

import re
from datetime import datetime
from typing import Annotated, Literal
from uuid import UUID

from pydantic import (
    AfterValidator,
    BaseModel,
    ConfigDict,
    Field,
    StringConstraints,
    model_validator,
)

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
_ROLL_NUMBER = re.compile(r"^[A-Z0-9][A-Z0-9/_.-]{0,31}$")


def _normalise_roll_number(value: str) -> str:
    value = value.strip().upper()
    if not _ROLL_NUMBER.match(value):
        raise ValueError("must be 1-32 letters, digits or / _ . -, starting with a letter or digit")
    return value


RollNumber = Annotated[
    str, StringConstraints(max_length=64), AfterValidator(_normalise_roll_number)
]


def _normalise_login(value: str) -> str:
    """An email (staff) or a roll number (candidates)."""
    return _normalise_email(value) if "@" in value else _normalise_roll_number(value)


LoginId = Annotated[str, StringConstraints(max_length=254), AfterValidator(_normalise_login)]
# Login accepts any length up to the cap so old passwords keep working if policy changes.
LoginPassword = Annotated[str, StringConstraints(min_length=1, max_length=1024)]
NewPassword = Annotated[str, StringConstraints(min_length=12, max_length=1024)]
FullName = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]


class _Model(BaseModel):
    model_config = ConfigDict(extra="forbid")


class LoginRequest(_Model):
    tenant: TenantSlug
    login: LoginId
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
    email: str | None
    roll_number: str | None
    full_name: str
    status: Literal["active", "disabled"]
    roles: list[RoleCode]
    created_at: datetime


class MeOut(UserOut):
    tenant: TenantOut


class UserCreate(_Model):
    email: Email | None = None
    roll_number: RollNumber | None = None
    full_name: FullName
    password: NewPassword
    roles: list[RoleCode] = Field(min_length=1, max_length=4)

    @model_validator(mode="after")
    def _needs_login(self) -> "UserCreate":
        if self.email is None and self.roll_number is None:
            raise ValueError("an email or a roll number is required")
        return self


class UserList(_Model):
    items: list[UserOut]
    limit: int
    offset: int


MAX_IMPORT_ROWS = 1000


class CandidateImportRow(_Model):
    roll_number: RollNumber
    full_name: FullName
    email: Email | None = None


class CandidateImport(_Model):
    candidates: list[CandidateImportRow] = Field(min_length=1, max_length=MAX_IMPORT_ROWS)

    @model_validator(mode="after")
    def _unique_rows(self) -> "CandidateImport":
        rolls = [c.roll_number for c in self.candidates]
        if len(set(rolls)) != len(rolls):
            raise ValueError("roll numbers must be unique within the file")
        emails = [c.email for c in self.candidates if c.email]
        if len(set(emails)) != len(emails):
            raise ValueError("emails must be unique within the file")
        return self


class ImportedCandidate(_Model):
    id: UUID
    roll_number: str
    full_name: str
    # Shown once so the admin can print credential slips; only its hash is stored.
    password: str


class CandidateImportResult(_Model):
    created: list[ImportedCandidate]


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
