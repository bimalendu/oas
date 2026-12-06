from collections.abc import AsyncIterator, Iterator

import pytest
from redis.asyncio import Redis
from testcontainers.community.valkey import ValkeyContainer

from oas_common.auth import SigningKey

VALKEY_IMAGE = "valkey/valkey:8.1-alpine"


@pytest.fixture(scope="session")
def signing_key() -> SigningKey:
    return SigningKey.generate()


@pytest.fixture(scope="session")
def valkey_url() -> Iterator[str]:
    with ValkeyContainer(VALKEY_IMAGE) as container:
        host = container.get_container_host_ip()
        port = container.get_exposed_port()
        yield f"redis://{host}:{port}/0"


@pytest.fixture
async def valkey(valkey_url: str) -> AsyncIterator[Redis]:
    client = Redis.from_url(valkey_url)
    await client.flushdb()
    yield client
    await client.aclose()
