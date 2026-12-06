from pathlib import Path

from pydantic import SecretStr

from oas_common.settings import CommonSettings


class Settings(CommonSettings):
    service_name: str = "core-api"

    # RS256 signing key (PKCS#8 PEM), inline or as a mounted file. In dev/test an
    # ephemeral key is generated when neither is set; in prod startup fails instead.
    jwt_signing_key: SecretStr | None = None
    jwt_signing_key_file: Path | None = None

    access_token_ttl_seconds: int = 900
    refresh_token_ttl_seconds: int = 14 * 24 * 3600
    # Only false for local plain-HTTP development.
    cookie_secure: bool = True

    # Argon2id cost (OWASP 2025 baseline: 19 MiB, 2 iterations, 1 lane).
    password_hash_memory_kib: int = 19_456
    password_hash_iterations: int = 2

    # Login rate limits. Exam halls put hundreds of candidates behind one NAT address,
    # so the per-IP limit is generous and brute force is capped per IP + account.
    login_limit_per_ip_account: int = 10
    login_limit_per_ip_account_window_s: int = 300
    login_limit_per_ip: int = 600
    login_limit_per_ip_window_s: int = 60
    login_limit_per_tenant: int = 6000
    login_limit_per_tenant_window_s: int = 60
