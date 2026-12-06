"""Password hashing (Argon2id) and opaque refresh/CSRF secrets."""

import asyncio
import hashlib
import hmac
import os
import secrets
from uuid import UUID

from cryptography.exceptions import InvalidKey
from cryptography.hazmat.primitives.kdf.argon2 import Argon2id


class PasswordHasher:
    """Argon2id via `cryptography`, stored as a PHC string ($argon2id$v=19$m=...,t=...,p=...$)."""

    def __init__(self, *, memory_kib: int, iterations: int, lanes: int = 1) -> None:
        self._memory_kib = memory_kib
        self._iterations = iterations
        self._lanes = lanes
        # Verified against when the account doesn't exist, so response time doesn't
        # reveal which emails are registered.
        self._dummy_hash = self.hash(secrets.token_urlsafe(16))

    def hash(self, password: str) -> str:
        kdf = Argon2id(
            salt=os.urandom(16),
            length=32,
            iterations=self._iterations,
            lanes=self._lanes,
            memory_cost=self._memory_kib,
        )
        return kdf.derive_phc_encoded(password.encode())

    def verify(self, password: str, phc_hash: str | None) -> bool:
        try:
            Argon2id.verify_phc_encoded(password.encode(), phc_hash or self._dummy_hash)
        except (InvalidKey, ValueError):
            return False
        return phc_hash is not None

    # Argon2 is deliberately slow; keep it off the event loop.
    async def hash_async(self, password: str) -> str:
        return await asyncio.to_thread(self.hash, password)

    async def verify_async(self, password: str, phc_hash: str | None) -> bool:
        return await asyncio.to_thread(self.verify, password, phc_hash)


def new_secret() -> str:
    return secrets.token_urlsafe(32)


def hash_secret(secret: str) -> bytes:
    """Refresh tokens are stored only as SHA-256 hashes: they are high-entropy, so no salt."""
    return hashlib.sha256(secret.encode()).digest()


def encode_refresh_cookie(tenant_id: UUID, secret: str) -> str:
    # The tenant id travels with the token so the lookup can run under that tenant's RLS.
    return f"{tenant_id}.{secret}"


def decode_refresh_cookie(value: str | None) -> tuple[UUID, str] | None:
    if not value or "." not in value:
        return None
    tenant_part, secret = value.split(".", 1)
    try:
        tenant_id = UUID(tenant_part)
    except ValueError:
        return None
    if not 32 <= len(secret) <= 64:
        return None
    return tenant_id, secret


def secrets_match(a: str | None, b: str | None) -> bool:
    return bool(a) and bool(b) and hmac.compare_digest(str(a), str(b))
