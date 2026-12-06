"""RS256 JWT issuing and verification, with keys published and fetched as a JWKS."""

import asyncio
import base64
import hashlib
import json
import time
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any, Protocol
from uuid import UUID, uuid4

import httpx
import jwt
import structlog
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from jwt.algorithms import RSAAlgorithm

from oas_common.errors import Unauthorized
from oas_common.tenancy import Principal

log = structlog.get_logger(__name__)

ALGORITHM = "RS256"
REQUIRED_CLAIMS = ["exp", "iat", "iss", "aud", "sub", "tid", "jti"]


def _b64url_uint(value: int) -> str:
    raw = value.to_bytes((value.bit_length() + 7) // 8, "big")
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode()


def _public_jwk(public_key: rsa.RSAPublicKey) -> dict[str, str]:
    numbers = public_key.public_numbers()
    jwk = {"e": _b64url_uint(numbers.e), "kty": "RSA", "n": _b64url_uint(numbers.n)}
    # RFC 7638 thumbprint as the key id: stable and derived from the key itself.
    canonical = json.dumps(jwk, separators=(",", ":"), sort_keys=True).encode()
    kid = base64.urlsafe_b64encode(hashlib.sha256(canonical).digest()).rstrip(b"=").decode()
    return {**jwk, "kid": kid, "use": "sig", "alg": ALGORITHM}


@dataclass(frozen=True, slots=True)
class SigningKey:
    private_key: rsa.RSAPrivateKey
    kid: str

    @classmethod
    def from_pem(cls, pem: bytes) -> "SigningKey":
        key = serialization.load_pem_private_key(pem, password=None)
        if not isinstance(key, rsa.RSAPrivateKey) or key.key_size < 2048:
            raise ValueError("JWT signing key must be an RSA private key of at least 2048 bits")
        return cls(private_key=key, kid=_public_jwk(key.public_key())["kid"])

    @classmethod
    def generate(cls) -> "SigningKey":
        key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        return cls(private_key=key, kid=_public_jwk(key.public_key())["kid"])

    def private_pem(self) -> bytes:
        return self.private_key.private_bytes(
            serialization.Encoding.PEM,
            serialization.PrivateFormat.PKCS8,
            serialization.NoEncryption(),
        )

    def public_jwk(self) -> dict[str, str]:
        return _public_jwk(self.private_key.public_key())


class TokenIssuer:
    def __init__(
        self, key: SigningKey, *, issuer: str, audience: str, access_ttl: timedelta
    ) -> None:
        self._key = key
        self._issuer = issuer
        self._audience = audience
        self._ttl = access_ttl

    @property
    def access_ttl_seconds(self) -> int:
        return int(self._ttl.total_seconds())

    def issue_access_token(
        self,
        *,
        user_id: UUID,
        tenant_id: UUID,
        roles: Iterable[str],
        now: datetime | None = None,
    ) -> str:
        issued = now or datetime.now(UTC)
        claims = {
            "iss": self._issuer,
            "aud": self._audience,
            "sub": str(user_id),
            "tid": str(tenant_id),
            "roles": sorted(roles),
            "iat": int(issued.timestamp()),
            "exp": int((issued + self._ttl).timestamp()),
            "jti": uuid4().hex,
        }
        return jwt.encode(
            claims, self._key.private_key, algorithm=ALGORITHM, headers={"kid": self._key.kid}
        )


class KeySource(Protocol):
    async def get_key(self, kid: str) -> rsa.RSAPublicKey | None: ...


def _load_jwks(jwks: Mapping[str, Any]) -> dict[str, rsa.RSAPublicKey]:
    keys: dict[str, rsa.RSAPublicKey] = {}
    for jwk in jwks.get("keys", []):
        if jwk.get("kty") != "RSA" or "kid" not in jwk or jwk.get("use", "sig") != "sig":
            continue
        key = RSAAlgorithm.from_jwk(jwk)
        if isinstance(key, rsa.RSAPublicKey):
            keys[jwk["kid"]] = key
    return keys


class StaticKeySource:
    """Verification keys known at startup (used by identity, which holds the keys)."""

    def __init__(self, jwks: Mapping[str, Any]) -> None:
        self._keys = _load_jwks(jwks)

    async def get_key(self, kid: str) -> rsa.RSAPublicKey | None:
        return self._keys.get(kid)


class JWKSKeySource:
    """Fetches identity's JWKS over HTTP and caches it. An unknown kid triggers a refetch
    (rate-limited), which picks up rotated keys without a restart."""

    def __init__(
        self,
        url: str,
        client: httpx.AsyncClient,
        *,
        cache_seconds: float = 300.0,
        min_refetch_seconds: float = 30.0,
    ) -> None:
        self._url = url
        self._client = client
        self._cache_seconds = cache_seconds
        self._min_refetch_seconds = min_refetch_seconds
        self._keys: dict[str, rsa.RSAPublicKey] = {}
        self._fetched_at = float("-inf")
        self._lock = asyncio.Lock()

    async def _refresh(self) -> None:
        response = await self._client.get(self._url, timeout=5.0)
        response.raise_for_status()
        self._keys = _load_jwks(response.json())
        self._fetched_at = time.monotonic()

    async def get_key(self, kid: str) -> rsa.RSAPublicKey | None:
        age = time.monotonic() - self._fetched_at
        if kid in self._keys and age < self._cache_seconds:
            return self._keys[kid]
        async with self._lock:
            age = time.monotonic() - self._fetched_at
            stale = age >= self._cache_seconds
            unknown = kid not in self._keys and age >= self._min_refetch_seconds
            if stale or unknown:
                try:
                    await self._refresh()
                except httpx.HTTPError:
                    log.warning("jwks_fetch_failed")
            return self._keys.get(kid)


class TokenVerifier:
    def __init__(
        self, keys: KeySource, *, issuer: str, audience: str, leeway_seconds: int = 30
    ) -> None:
        self._keys = keys
        self._issuer = issuer
        self._audience = audience
        self._leeway = leeway_seconds

    async def verify(self, token: str) -> Principal:
        try:
            header = jwt.get_unverified_header(token)
        except jwt.PyJWTError as exc:
            raise Unauthorized("Invalid token") from exc
        if header.get("alg") != ALGORITHM or not isinstance(header.get("kid"), str):
            raise Unauthorized("Invalid token")
        key = await self._keys.get_key(header["kid"])
        if key is None:
            raise Unauthorized("Invalid token")
        try:
            claims = jwt.decode(
                token,
                key,
                algorithms=[ALGORITHM],
                audience=self._audience,
                issuer=self._issuer,
                leeway=self._leeway,
                options={"require": REQUIRED_CLAIMS},
            )
            roles = claims.get("roles", [])
            if not isinstance(roles, list) or not all(isinstance(r, str) for r in roles):
                raise Unauthorized("Invalid token")
            return Principal(
                user_id=UUID(claims["sub"]),
                tenant_id=UUID(claims["tid"]),
                roles=frozenset(roles),
            )
        except jwt.ExpiredSignatureError as exc:
            raise Unauthorized("Token expired") from exc
        except (jwt.PyJWTError, ValueError, TypeError) as exc:
            raise Unauthorized("Invalid token") from exc
