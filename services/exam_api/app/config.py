from pydantic import SecretStr

from oas_common.settings import CommonSettings


class Settings(CommonSettings):
    service_name: str = "exam-api"

    # identity's public keys; tokens are verified locally against them.
    jwks_url: str = "http://core-api:8000/.well-known/jwks.json"
    # core-api's internal routes (paper delivery when an exam is created).
    core_api_internal_url: str = "http://core-api:8000"

    # Same key-encryption key as core-api (OAS_BUNDLE_KEK); unwraps bundle keys at start.
    bundle_kek: SecretStr | None = None
    bundle_key_cache_seconds: int = 6 * 3600
