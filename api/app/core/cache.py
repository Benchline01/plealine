"""Shared Redis connection for short-lived application caches."""
from functools import lru_cache

import redis

from .config import get_settings


@lru_cache
def get_redis_client() -> redis.Redis | None:
    url = get_settings().redis_url
    if not url:
        return None
    return redis.Redis.from_url(url, decode_responses=True, socket_connect_timeout=0.2, socket_timeout=0.2)
