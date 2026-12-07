"""Base settings shared by every service. Values come from OAS_* environment variables."""

from typing import Literal

from pydantic import SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class CommonSettings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="OAS_", env_nested_delimiter="__", extra="ignore", frozen=True
    )

    # "prod" is the default so that dev conveniences (ephemeral keys, plain-HTTP cookies)
    # are never switched on by accident.
    env: Literal["dev", "test", "prod"] = "prod"
    service_name: str = "oas"

    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR"] = "INFO"
    log_json: bool = True

    # Runtime connection: must use the non-owner application role so RLS applies.
    database_url: SecretStr
    db_pool_size: int = 10
    db_max_overflow: int = 10

    valkey_url: SecretStr = SecretStr("redis://localhost:6379/0")

    jwt_issuer: str = "oas-identity"
    jwt_audience: str = "oas"

    # Shared secret for service-to-service calls on /internal/* routes. Unset closes them.
    internal_token: SecretStr | None = None

    # Tracing exports over OTLP/HTTP; endpoint and headers use the standard OTEL_* variables.
    otel_enabled: bool = False
