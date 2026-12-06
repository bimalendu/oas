from redis.asyncio import Redis

from oas_common.ratelimit import RateLimiter


async def test_allows_up_to_limit_then_blocks(valkey: Redis) -> None:
    limiter = RateLimiter(valkey)
    results = [await limiter.hit("k", limit=3, window_seconds=60) for _ in range(5)]
    assert [r.allowed for r in results] == [True, True, True, False, False]
    assert 1 <= results[-1].retry_after <= 61


async def test_keys_are_independent(valkey: Redis) -> None:
    limiter = RateLimiter(valkey)
    assert (await limiter.hit("a", limit=1, window_seconds=60)).allowed
    assert (await limiter.hit("b", limit=1, window_seconds=60)).allowed
    assert not (await limiter.hit("a", limit=1, window_seconds=60)).allowed


async def test_fails_open_when_valkey_unreachable() -> None:
    client = Redis.from_url("redis://127.0.0.1:1/0", socket_connect_timeout=0.2)
    try:
        result = await RateLimiter(client).hit("k", limit=0, window_seconds=60)
    finally:
        await client.aclose()
    assert result.allowed
