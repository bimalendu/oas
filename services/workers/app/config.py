"""Worker settings (OAS_* env vars). Workers hold no database credentials: they reach the
services' internal routes over HTTP with the shared internal token."""

from typing import Literal

from pydantic import SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="OAS_", extra="ignore", frozen=True)

    env: Literal["dev", "test", "prod"] = "prod"
    service_name: str = "workers"
    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR"] = "INFO"
    log_json: bool = True

    # Celery broker: Valkey through a redis:// URL.
    valkey_url: SecretStr = SecretStr("redis://localhost:6379/0")
    internal_token: SecretStr | None = None
    core_api_internal_url: str = "http://core-api:8000"
    exam_api_internal_url: str = "http://exam-api:8000"

    relay_interval_seconds: float = 2.0
    sweep_interval_seconds: float = 30.0
    http_timeout_seconds: float = 10.0
