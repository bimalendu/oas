"""identity REST API, mounted at /api/identity/v1."""

import hashlib
from datetime import timedelta
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Cookie, Header, Query, Request, Response, status
from fastapi.responses import JSONResponse

from app.config import Settings
from app.deps import (
    Admin,
    AppSettings,
    CurrentPrincipal,
    Hasher,
    Issuer,
    Limiter,
    TenantDB,
    UnscopedDB,
)
from oas_common.db import set_tenant
from oas_common.errors import Forbidden, NotFound, RateLimited, Unauthorized, problem_response
from oas_common.ratelimit import RateLimiter

from . import services
from .models import Consent, User
from .schemas import (
    CandidateImport,
    CandidateImportResult,
    ConsentGrant,
    ConsentOut,
    ConsentPurpose,
    LoginRequest,
    ImportedCandidate,
    MeOut,
    RoleCode,
    RoleOut,
    RolesUpdate,
    TenantOut,
    TokenResponse,
    UserCreate,
    UserList,
    UserOut,
)
from .security import decode_refresh_cookie, encode_refresh_cookie, new_secret, secrets_match

PREFIX = "/api/identity/v1"
AUTH_PATH = f"{PREFIX}/auth"
REFRESH_COOKIE = "oas_refresh"
CSRF_COOKIE = "oas_csrf"
CSRF_HEADER = "X-CSRF-Token"

router = APIRouter(prefix=PREFIX, tags=["identity"])


# --- helpers -----------------------------------------------------------------------------


def _user_out(user: User, roles: list[str]) -> UserOut:
    return UserOut.model_validate(
        {
            "id": user.id,
            "email": user.email,
            "roll_number": user.roll_number,
            "full_name": user.full_name,
            "status": user.status,
            "roles": roles,
            "created_at": user.created_at,
        }
    )


def _set_session_cookies(
    response: Response, settings: Settings, tenant_id: UUID, refresh_secret: str
) -> None:
    max_age = settings.refresh_token_ttl_seconds
    # The refresh token is only ever sent to the auth endpoints and is invisible to JS.
    response.set_cookie(
        REFRESH_COOKIE,
        encode_refresh_cookie(tenant_id, refresh_secret),
        max_age=max_age,
        path=AUTH_PATH,
        secure=settings.cookie_secure,
        httponly=True,
        samesite="strict",
    )
    # Double-submit CSRF token: JS reads it and echoes it in X-CSRF-Token.
    response.set_cookie(
        CSRF_COOKIE,
        new_secret(),
        max_age=max_age,
        path="/",
        secure=settings.cookie_secure,
        httponly=False,
        samesite="strict",
    )


def _clear_session_cookies(response: Response, settings: Settings) -> None:
    for name, path, httponly in ((REFRESH_COOKIE, AUTH_PATH, True), (CSRF_COOKIE, "/", False)):
        response.delete_cookie(
            name, path=path, secure=settings.cookie_secure, httponly=httponly, samesite="strict"
        )


def _require_csrf(csrf_cookie: str | None, csrf_header: str | None) -> None:
    if not secrets_match(csrf_cookie, csrf_header):
        raise Forbidden("Missing or invalid CSRF token")


async def _enforce(limiter: RateLimiter, key: str, limit: int, window: int) -> None:
    result = await limiter.hit(key, limit=limit, window_seconds=window)
    if not result.allowed:
        raise RateLimited(result.retry_after)


def _client_ip(request: Request) -> str:
    return request.client.host if request.client else "unknown"


# --- auth --------------------------------------------------------------------------------


@router.post("/auth/login", response_model=TokenResponse)
async def login(
    body: LoginRequest,
    request: Request,
    response: Response,
    db: UnscopedDB,
    settings: AppSettings,
    issuer: Issuer,
    hasher: Hasher,
    limiter: Limiter,
) -> TokenResponse:
    ip = _client_ip(request)
    # Hash the account so neither logins nor raw addresses end up as Valkey keys.
    account = hashlib.sha256(f"{body.tenant}\x00{body.login}\x00{ip}".encode()).hexdigest()[:32]
    ip_key = hashlib.sha256(ip.encode()).hexdigest()[:32]
    await _enforce(
        limiter,
        f"login:acct:{account}",
        settings.login_limit_per_ip_account,
        settings.login_limit_per_ip_account_window_s,
    )
    await _enforce(
        limiter,
        f"login:ip:{ip_key}",
        settings.login_limit_per_ip,
        settings.login_limit_per_ip_window_s,
    )

    tenant_id = await services.resolve_tenant_id(db, body.tenant)
    if tenant_id is None:
        await hasher.verify_async(body.password, None)  # same timing as a wrong password
        raise Unauthorized("Invalid organisation, login or password")
    await _enforce(
        limiter,
        f"login:tenant:{tenant_id}",
        settings.login_limit_per_tenant,
        settings.login_limit_per_tenant_window_s,
    )

    await set_tenant(db, tenant_id)
    user = await services.authenticate(db, hasher, login=body.login, password=body.password)
    if user is None:
        raise Unauthorized("Invalid organisation, login or password")

    roles = (await services.roles_for(db, [user.id]))[user.id]
    refresh = await services.issue_refresh_token(
        db,
        tenant_id=tenant_id,
        user_id=user.id,
        ttl=timedelta(seconds=settings.refresh_token_ttl_seconds),
    )
    await services.audit(
        db,
        tenant_id=tenant_id,
        actor_user_id=user.id,
        action="auth.login",
        target_type="user",
        target_id=user.id,
    )
    _set_session_cookies(response, settings, tenant_id, refresh)
    token = issuer.issue_access_token(user_id=user.id, tenant_id=tenant_id, roles=roles)
    return TokenResponse(access_token=token, expires_in=issuer.access_ttl_seconds)


@router.post(
    "/auth/refresh",
    response_model=TokenResponse,
    responses={401: {"description": "Refresh token missing, expired, revoked or reused"}},
)
async def refresh(
    response: Response,
    db: UnscopedDB,
    settings: AppSettings,
    issuer: Issuer,
    oas_refresh: Annotated[str | None, Cookie()] = None,
    oas_csrf: Annotated[str | None, Cookie()] = None,
    x_csrf_token: Annotated[str | None, Header()] = None,
) -> TokenResponse | JSONResponse:
    _require_csrf(oas_csrf, x_csrf_token)
    decoded = decode_refresh_cookie(oas_refresh)
    if decoded is None:
        raise Unauthorized("Not signed in")
    tenant_id, secret = decoded

    await set_tenant(db, tenant_id)
    result = await services.rotate_refresh_token(
        db,
        tenant_id=tenant_id,
        secret=secret,
        ttl=timedelta(seconds=settings.refresh_token_ttl_seconds),
    )
    if result.user is None or result.secret is None:
        # Return (not raise) so the transaction commits: a reused token's family revocation
        # must persist.
        failed = problem_response(
            401,
            "unauthorized",
            "Authentication required",
            "Session expired; sign in again",
            headers={"WWW-Authenticate": "Bearer"},
        )
        _clear_session_cookies(failed, settings)
        return failed

    roles = (await services.roles_for(db, [result.user.id]))[result.user.id]
    _set_session_cookies(response, settings, tenant_id, result.secret)
    token = issuer.issue_access_token(user_id=result.user.id, tenant_id=tenant_id, roles=roles)
    return TokenResponse(access_token=token, expires_in=issuer.access_ttl_seconds)


@router.post("/auth/logout", status_code=status.HTTP_204_NO_CONTENT)
async def logout(
    db: UnscopedDB,
    settings: AppSettings,
    oas_refresh: Annotated[str | None, Cookie()] = None,
    oas_csrf: Annotated[str | None, Cookie()] = None,
    x_csrf_token: Annotated[str | None, Header()] = None,
) -> Response:
    _require_csrf(oas_csrf, x_csrf_token)
    decoded = decode_refresh_cookie(oas_refresh)
    if decoded is not None:
        tenant_id, secret = decoded
        await set_tenant(db, tenant_id)
        await services.revoke_by_secret(db, secret)
    response = Response(status_code=status.HTTP_204_NO_CONTENT)
    _clear_session_cookies(response, settings)
    return response


# --- current user and tenant -------------------------------------------------------------


@router.get("/me", response_model=MeOut)
async def me(principal: CurrentPrincipal, db: TenantDB) -> MeOut:
    user = await services.get_user(db, principal.user_id)
    roles = (await services.roles_for(db, [user.id]))[user.id]
    tenant = await services.get_current_tenant(db)
    return MeOut.model_validate(
        {**_user_out(user, roles).model_dump(), "tenant": TenantOut.model_validate(tenant)}
    )


@router.get("/tenant", response_model=TenantOut)
async def current_tenant(_principal: CurrentPrincipal, db: TenantDB) -> TenantOut:
    return TenantOut.model_validate(await services.get_current_tenant(db))


@router.get("/roles", response_model=list[RoleOut])
async def roles(_principal: CurrentPrincipal, db: TenantDB) -> list[RoleOut]:
    return [RoleOut.model_validate(r) for r in await services.list_roles(db)]


# --- user administration -----------------------------------------------------------------


@router.post("/users", response_model=UserOut, status_code=status.HTTP_201_CREATED)
async def create_user(body: UserCreate, admin: Admin, db: TenantDB, hasher: Hasher) -> UserOut:
    user = await services.create_user(
        db,
        hasher,
        tenant_id=admin.tenant_id,
        actor_user_id=admin.user_id,
        email=body.email,
        roll_number=body.roll_number,
        full_name=body.full_name,
        password=body.password,
        roles=body.roles,
    )
    return _user_out(user, sorted(set(body.roles)))


@router.post(
    "/users/import", response_model=CandidateImportResult, status_code=status.HTTP_201_CREATED
)
async def import_candidates(
    body: CandidateImport, admin: Admin, db: TenantDB, hasher: Hasher
) -> CandidateImportResult:
    """Create candidate accounts from a roster (the UI parses the CSV). The generated passwords
    are returned once, for printing, and never again."""
    created = await services.import_candidates(
        db,
        hasher,
        tenant_id=admin.tenant_id,
        actor_user_id=admin.user_id,
        rows=[services.CandidateRow(c.roll_number, c.full_name, c.email) for c in body.candidates],
    )
    return CandidateImportResult(
        created=[
            ImportedCandidate(
                id=u.id, roll_number=u.roll_number or "", full_name=u.full_name, password=p
            )
            for u, p in created
        ]
    )


@router.get("/users", response_model=UserList)
async def list_users(
    _admin: Admin,
    db: TenantDB,
    limit: Annotated[int, Query(ge=1, le=500)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
    role: RoleCode | None = None,
) -> UserList:
    users = await services.list_users(db, limit=limit, offset=offset, role=role)
    roles = await services.roles_for(db, [u.id for u in users])
    return UserList(items=[_user_out(u, roles[u.id]) for u in users], limit=limit, offset=offset)


@router.get("/users/{user_id}", response_model=UserOut)
async def get_user(user_id: UUID, principal: CurrentPrincipal, db: TenantDB) -> UserOut:
    if user_id != principal.user_id and not principal.has_any_role("admin"):
        raise NotFound("User not found")  # don't reveal which ids exist
    user = await services.get_user(db, user_id)
    return _user_out(user, (await services.roles_for(db, [user.id]))[user.id])


@router.put("/users/{user_id}/roles", response_model=UserOut)
async def set_user_roles(user_id: UUID, body: RolesUpdate, admin: Admin, db: TenantDB) -> UserOut:
    roles = await services.set_user_roles(
        db,
        tenant_id=admin.tenant_id,
        actor_user_id=admin.user_id,
        user_id=user_id,
        roles=body.roles,
    )
    return _user_out(await services.get_user(db, user_id), roles)


# --- consents ----------------------------------------------------------------------------


def _consent_out(consent: Consent) -> ConsentOut:
    return ConsentOut.model_validate(consent)


@router.get("/me/consents", response_model=list[ConsentOut])
async def list_my_consents(principal: CurrentPrincipal, db: TenantDB) -> list[ConsentOut]:
    return [_consent_out(c) for c in await services.list_consents(db, principal.user_id)]


@router.post("/me/consents", response_model=ConsentOut)
async def grant_my_consent(
    body: ConsentGrant, principal: CurrentPrincipal, db: TenantDB
) -> ConsentOut:
    consent = await services.grant_consent(
        db,
        tenant_id=principal.tenant_id,
        user_id=principal.user_id,
        purpose=body.purpose,
        version=body.version,
    )
    return _consent_out(consent)


@router.post("/me/consents/{purpose}/withdraw", response_model=ConsentOut)
async def withdraw_my_consent(
    purpose: ConsentPurpose, principal: CurrentPrincipal, db: TenantDB
) -> ConsentOut:
    consent = await services.withdraw_consent(
        db, tenant_id=principal.tenant_id, user_id=principal.user_id, purpose=purpose
    )
    return _consent_out(consent)
