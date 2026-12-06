"""Fixed-window rate limiting in Valkey."""

import time
from dataclasses import dataclass

import structlog
from redis.asyncio import Redis
from redis.exceptions import RedisError

log = structlog.get_logger(__name__)


@dataclass(frozen=True, slots=True)
class RateLimitResult:
    allowed: bool
    retry_after: int


class RateLimiter:
    def __init__(self, client: "Redis", *, prefix: str = "rl") -> None:
        self._client = client
        self._prefix = prefix

    async def hit(self, key: str, *, limit: int, window_seconds: int) -> RateLimitResult:
        """Count one hit against `key`. Fails open if Valkey is unreachable, so a cache
        outage cannot lock every candidate out at the start of an exam."""
        now = time.time()
        bucket = int(now // window_seconds)
        redis_key = f"{self._prefix}:{key}:{bucket}"
        try:
            async with self._client.pipeline(transaction=True) as pipe:
                pipe.incr(redis_key)
                pipe.expire(redis_key, window_seconds, nx=True)
                count, _ = await pipe.execute()
        except RedisError:
            log.warning("rate_limiter_unavailable")
            return RateLimitResult(allowed=True, retry_after=0)
        retry_after = int((bucket + 1) * window_seconds - now) + 1
        return RateLimitResult(allowed=int(count) <= limit, retry_after=retry_after)
