import base64
from uuid import uuid4

import pytest
from pydantic import SecretStr

from oas_common import bundle_crypto
from oas_common.bundle_crypto import DecryptionError, KeyWrapper


def test_round_trip_and_layout() -> None:
    set_id = uuid4()
    key = bundle_crypto.new_key()
    blob = bundle_crypto.encrypt(key, b'{"questions": []}', set_id)
    # nonce + ciphertext + 16-byte tag, the layout WebCrypto's AES-GCM decrypt expects
    assert len(blob) == 12 + len(b'{"questions": []}') + 16
    assert bundle_crypto.decrypt(key, blob, set_id) == b'{"questions": []}'


def test_bundle_is_bound_to_its_paper_set() -> None:
    key = bundle_crypto.new_key()
    blob = bundle_crypto.encrypt(key, b"paper", uuid4())
    with pytest.raises(DecryptionError):
        bundle_crypto.decrypt(key, blob, uuid4())


def test_tampering_is_detected() -> None:
    set_id = uuid4()
    key = bundle_crypto.new_key()
    blob = bytearray(bundle_crypto.encrypt(key, b"paper", set_id))
    blob[-1] ^= 1
    with pytest.raises(DecryptionError):
        bundle_crypto.decrypt(key, bytes(blob), set_id)


def test_key_wrapping() -> None:
    wrapper = KeyWrapper(SecretStr(bundle_crypto.generate_kek_b64()))
    set_id = uuid4()
    key = bundle_crypto.new_key()
    wrapped = wrapper.wrap(key, set_id)
    assert key not in wrapped
    assert wrapper.unwrap(wrapped, set_id) == key
    with pytest.raises(DecryptionError):
        wrapper.unwrap(wrapped, uuid4())
    with pytest.raises(DecryptionError):
        KeyWrapper(SecretStr(bundle_crypto.generate_kek_b64())).unwrap(wrapped, set_id)


def test_kek_must_be_32_bytes() -> None:
    with pytest.raises(ValueError):
        KeyWrapper(SecretStr(base64.b64encode(b"short").decode()))
