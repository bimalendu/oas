"""AES-256-GCM for paper bundles and envelope encryption of their keys.

A bundle blob is `nonce (12 bytes) || ciphertext || tag (16 bytes)`, which is exactly what the
browser's WebCrypto AES-GCM decrypt expects (tag appended). The paper set id is the
associated data, so a blob cannot be passed off as another set's bundle.

Each bundle key is stored wrapped (AES-GCM) under the deployment's key-encryption key (KEK),
shared by core-api (which wraps) and exam-api (which unwraps at exam start).
"""

import base64
import os
from uuid import UUID

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from pydantic import SecretStr

KEY_BYTES = 32
NONCE_BYTES = 12


class DecryptionError(Exception):
    pass


def _aad(paper_set_id: UUID) -> bytes:
    return b"oas-bundle:" + paper_set_id.bytes


def new_key() -> bytes:
    return AESGCM.generate_key(bit_length=KEY_BYTES * 8)


def encrypt(key: bytes, plaintext: bytes, paper_set_id: UUID) -> bytes:
    nonce = os.urandom(NONCE_BYTES)
    return nonce + AESGCM(key).encrypt(nonce, plaintext, _aad(paper_set_id))


def decrypt(key: bytes, blob: bytes, paper_set_id: UUID) -> bytes:
    nonce, ciphertext = blob[:NONCE_BYTES], blob[NONCE_BYTES:]
    try:
        return AESGCM(key).decrypt(nonce, ciphertext, _aad(paper_set_id))
    except InvalidTag as exc:
        raise DecryptionError("bundle authentication failed") from exc


class KeyWrapper:
    """Wraps and unwraps bundle keys with the KEK (OAS_BUNDLE_KEK: 32 bytes, base64)."""

    def __init__(self, kek: SecretStr | bytes) -> None:
        raw = kek if isinstance(kek, bytes) else base64.b64decode(kek.get_secret_value())
        if len(raw) != KEY_BYTES:
            raise ValueError("The bundle KEK must be 32 bytes (base64-encoded)")
        self._aead = AESGCM(raw)

    def wrap(self, key: bytes, paper_set_id: UUID) -> bytes:
        nonce = os.urandom(NONCE_BYTES)
        return nonce + self._aead.encrypt(nonce, key, b"oas-bundle-key:" + paper_set_id.bytes)

    def unwrap(self, wrapped: bytes, paper_set_id: UUID) -> bytes:
        nonce, ciphertext = wrapped[:NONCE_BYTES], wrapped[NONCE_BYTES:]
        try:
            return self._aead.decrypt(nonce, ciphertext, b"oas-bundle-key:" + paper_set_id.bytes)
        except InvalidTag as exc:
            raise DecryptionError("bundle key unwrap failed") from exc


def generate_kek_b64() -> str:
    return base64.b64encode(new_key()).decode()
