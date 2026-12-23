"""Ограничение частоты запросов в Redis; без Redis запросы не блокируются."""

import hashlib
import logging

from fastapi import Request
from redis.asyncio import Redis
from redis.exceptions import RedisError

from app.config import get_settings
from app.errors import ApiError

logger = logging.getLogger(__name__)


async def limit(name: str, key: str, times: int, seconds: int) -> None:
    """Не больше ``times`` обращений за ``seconds``; иначе 429 с Retry-After."""
    digest = hashlib.sha256(key.encode()).hexdigest()[:32]  # почта и IP в Redis не хранятся
    redis_key = f"rate:{name}:{digest}"
    client = Redis.from_url(
        get_settings().redis_url, socket_connect_timeout=0.5, socket_timeout=0.5
    )
    try:
        async with client.pipeline(transaction=True) as pipe:
            pipe.set(redis_key, 0, ex=seconds, nx=True)
            pipe.incr(redis_key)
            pipe.ttl(redis_key)
            _, count, ttl = await pipe.execute()
    except (RedisError, OSError) as exc:
        logger.warning("Rate limiter is unavailable (%s)", type(exc).__name__)
        return
    finally:
        await client.aclose()
    if count > times:
        raise ApiError(
            429,
            "too_many_requests",
            "Слишком много попыток. Повторите позже",
            {"Retry-After": str(max(int(ttl), 1))},
        )


def client_ip(request: Request) -> str:
    return request.client.host if request.client else "unknown"
