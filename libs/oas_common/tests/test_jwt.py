from datetime import UTC, datetime, timedelta
from uuid import uuid4

import httpx
import jwt as pyjwt
import pytest

from oas_common.auth import (
    JWKSKeySource,
    SigningKey,
    StaticKeySource,
    TokenIssuer,
    TokenVerifier,
)
from oas_common.errors import Unauthorized

ISS, AUD = "oas-identity", "oas"


def make_issuer(key: SigningKey, ttl: timedelta = timedelta(minutes=15)) -> TokenIssuer:
    return TokenIssuer(key, issuer=ISS, audience=AUD, access_ttl=ttl)


def make_verifier(key: SigningKey) -> TokenVerifier:
    return TokenVerifier(StaticKeySource({"keys": [key.public_jwk()]}), issuer=ISS, audience=AUD)


async def test_round_trip(signing_key: SigningKey) -> None:
    user_id, tenant_id = uuid4(), uuid4()
    token = make_issuer(signing_key).issue_access_token(
        user_id=user_id, tenant_id=tenant_id, roles=["author", "admin"]
    )
    principal = await make_verifier(signing_key).verify(token)
    assert principal.user_id == user_id
    assert principal.tenant_id == tenant_id
    assert principal.roles == frozenset({"admin", "author"})


async def test_kid_is_stable_rfc7638_thumbprint(signing_key: SigningKey) -> None:
    reloaded = SigningKey.from_pem(signing_key.private_pem())
    assert reloaded.kid == signing_key.kid
    assert (
        pyjwt.get_unverified_header(
            make_issuer(signing_key).issue_access_token(
                user_id=uuid4(), tenant_id=uuid4(), roles=[]
            )
        )["kid"]
        == signing_key.kid
    )


async def test_expired_token_rejected(signing_key: SigningKey) -> None:
    token = make_issuer(signing_key).issue_access_token(
        user_id=uuid4(),
        tenant_id=uuid4(),
        roles=[],
        now=datetime.now(UTC) - timedelta(hours=1),
    )
    with pytest.raises(Unauthorized, match="expired"):
        await make_verifier(signing_key).verify(token)


async def test_token_from_other_key_rejected(signing_key: SigningKey) -> None:
    other = SigningKey.generate()
    token = make_issuer(other).issue_access_token(user_id=uuid4(), tenant_id=uuid4(), roles=[])
    with pytest.raises(Unauthorized):
        await make_verifier(signing_key).verify(token)


async def test_forged_kid_with_other_key_rejected(signing_key: SigningKey) -> None:
    other = SigningKey.generate()
    forged = pyjwt.encode(
        {
            "iss": ISS,
            "aud": AUD,
            "sub": str(uuid4()),
            "tid": str(uuid4()),
            "jti": "x",
            "iat": int(datetime.now(UTC).timestamp()),
            "exp": int((datetime.now(UTC) + timedelta(minutes=5)).timestamp()),
        },
        other.private_key,
        algorithm="RS256",
        headers={"kid": signing_key.kid},
    )
    with pytest.raises(Unauthorized):
        await make_verifier(signing_key).verify(forged)


@pytest.mark.parametrize("field", ["aud", "iss"])
async def test_wrong_audience_or_issuer_rejected(signing_key: SigningKey, field: str) -> None:
    kwargs = {"issuer": ISS, "audience": AUD, "access_ttl": timedelta(minutes=5)}
    kwargs["audience" if field == "aud" else "issuer"] = "someone-else"
    token = TokenIssuer(signing_key, **kwargs).issue_access_token(  # type: ignore[arg-type]
        user_id=uuid4(), tenant_id=uuid4(), roles=[]
    )
    with pytest.raises(Unauthorized):
        await make_verifier(signing_key).verify(token)


async def test_hs256_and_none_algorithms_rejected(signing_key: SigningKey) -> None:
    claims = {"sub": str(uuid4()), "tid": str(uuid4())}
    for token in (
        pyjwt.encode(claims, "secret-key-that-is-long-enough-32b", algorithm="HS256"),
        pyjwt.encode(claims, "", algorithm="none"),
        "not-a-jwt",
    ):
        with pytest.raises(Unauthorized):
            await make_verifier(signing_key).verify(token)


async def test_jwks_source_fetches_caches_and_refetches_on_rotation() -> None:
    old_key, new_key = SigningKey.generate(), SigningKey.generate()
    published = {"keys": [old_key.public_jwk()]}
    calls = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return httpx.Response(200, json=published)

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        source = JWKSKeySource(
            "https://identity/.well-known/jwks.json", client, min_refetch_seconds=0
        )
        verifier = TokenVerifier(source, issuer=ISS, audience=AUD)

        for _ in range(3):
            await verifier.verify(
                make_issuer(old_key).issue_access_token(
                    user_id=uuid4(), tenant_id=uuid4(), roles=[]
                )
            )
        assert calls == 1  # cached

        published = {"keys": [old_key.public_jwk(), new_key.public_jwk()]}
        await verifier.verify(
            make_issuer(new_key).issue_access_token(user_id=uuid4(), tenant_id=uuid4(), roles=[])
        )
        assert calls == 2  # unknown kid triggered one refetch


async def test_jwks_fetch_failure_rejects_token() -> None:
    key = SigningKey.generate()

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(503)

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        verifier = TokenVerifier(
            JWKSKeySource("https://identity/jwks", client), issuer=ISS, audience=AUD
        )
        token = make_issuer(key).issue_access_token(user_id=uuid4(), tenant_id=uuid4(), roles=[])
        with pytest.raises(Unauthorized):
            await verifier.verify(token)


def test_small_or_non_rsa_keys_refused() -> None:
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric import ec

    ec_pem = ec.generate_private_key(ec.SECP256R1()).private_bytes(
        serialization.Encoding.PEM,
        serialization.PrivateFormat.PKCS8,
        serialization.NoEncryption(),
    )
    with pytest.raises(ValueError):
        SigningKey.from_pem(ec_pem)
