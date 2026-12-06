import asyncio

import httpx
import pytest

from app import cli
from app.config import Settings
from tests.helpers import login


async def test_create_tenant_is_idempotent(
    settings: Settings,
    client: httpx.AsyncClient,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setenv("OAS_DATABASE_URL", settings.database_url.get_secret_value())
    monkeypatch.setenv("OAS_PASSWORD_HASH_MEMORY_KIB", "1024")
    monkeypatch.setenv("OAS_PASSWORD_HASH_ITERATIONS", "1")
    monkeypatch.setenv("OAS_BOOTSTRAP_ADMIN_PASSWORD", "bootstrap-password-1")
    argv = [
        "create-tenant",
        "--slug",
        "cli-school",
        "--name",
        "CLI School",
        "--admin-email",
        "Head@CLI-School.test",
        "--admin-name",
        "Head Teacher",
    ]
    assert await asyncio.to_thread(cli.main, argv) == 0
    assert "Created tenant 'cli-school'" in capsys.readouterr().out
    assert await asyncio.to_thread(cli.main, argv) == 0
    assert "already exists" in capsys.readouterr().out

    await login(client, "cli-school", "head@cli-school.test", "bootstrap-password-1")


async def test_create_tenant_rejects_weak_password(
    settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("OAS_DATABASE_URL", settings.database_url.get_secret_value())
    monkeypatch.setenv("OAS_BOOTSTRAP_ADMIN_PASSWORD", "short")
    argv = [
        "create-tenant",
        "--slug",
        "weak",
        "--name",
        "W",
        "--admin-email",
        "a@b.test",
        "--admin-name",
        "A",
    ]
    assert await asyncio.to_thread(cli.main, argv) == 2
