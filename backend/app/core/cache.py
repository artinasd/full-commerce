from __future__ import annotations

import time
from typing import Any

from app.core.config import get_settings


class Cache:
    """Redis-backed cache with an in-process fallback for local development."""

    _MAX_MEMORY_KEYS = 10_000

    def __init__(self) -> None:
        self._redis = None
        self._memory: dict[str, tuple[Any, float | None]] = {}

    def _prune_memory(self) -> None:
        if len(self._memory) < self._MAX_MEMORY_KEYS:
            return
        now = time.monotonic()
        expired = [k for k, (_, exp) in self._memory.items() if exp is not None and exp < now]
        for k in expired:
            self._memory.pop(k, None)
        if len(self._memory) >= self._MAX_MEMORY_KEYS:
            # Drop oldest inserted keys to keep dev memory bounded.
            overflow = len(self._memory) - self._MAX_MEMORY_KEYS + 1
            for k in list(self._memory.keys())[:overflow]:
                self._memory.pop(k, None)

    async def connect(self) -> None:
        settings = get_settings()
        if not settings.redis_url:
            if settings.is_production:
                raise RuntimeError("REDIS_URL is required in production")
            return
        try:
            import redis.asyncio as aioredis

            client = aioredis.from_url(settings.redis_url, decode_responses=True, socket_timeout=5, socket_connect_timeout=5)
            await client.ping()
            self._redis = client
        except Exception:
            self._redis = None
            if settings.is_production:
                raise RuntimeError("Shared Redis unavailable") from None

    async def close(self) -> None:
        if self._redis is not None:
            await self._redis.aclose()
            self._redis = None

    def _mem_get(self, key: str) -> Any | None:
        entry = self._memory.get(key)
        if entry is None:
            return None
        value, expires_at = entry
        if expires_at is not None and expires_at < time.monotonic():
            self._memory.pop(key, None)
            return None
        return value

    async def get(self, key: str) -> str | None:
        if self._redis is not None:
            return await self._redis.get(key)
        value = self._mem_get(key)
        return None if value is None else str(value)

    async def set(self, key: str, value: str, ttl: int | None = None) -> None:
        if self._redis is not None:
            await self._redis.set(key, value, ex=ttl)
            return
        self._prune_memory()
        self._memory[key] = (value, time.monotonic() + ttl if ttl else None)

    async def delete(self, key: str) -> None:
        if self._redis is not None:
            await self._redis.delete(key)
            return
        self._memory.pop(key, None)

    async def incr(self, key: str, ttl: int) -> int:
        if self._redis is not None:
            return int(await self._redis.eval(
                "local n=redis.call('incr',KEYS[1]); "
                "if n==1 then redis.call('expire',KEYS[1],ARGV[1]) end; return n", 1, key, ttl,
            ))
        self._prune_memory()
        current = int(self._mem_get(key) or 0) + 1
        expires_at = self._memory.get(key, (None, None))[1] or (time.monotonic() + ttl)
        self._memory[key] = (current, expires_at)
        return current


    async def ping(self) -> bool:
        if self._redis is not None:
            try:
                return bool(await self._redis.ping())
            except Exception:
                return False
        return not get_settings().is_production

    async def acquire_lock(self, key: str, owner: str, ttl: int = 55) -> bool:
        if self._redis is not None:
            return bool(await self._redis.set(key, owner, nx=True, ex=ttl))
        if self._mem_get(key) is not None:
            return False
        await self.set(key, owner, ttl)
        return True

    async def renew_lock(self, key: str, owner: str, ttl: int = 55) -> bool:
        if self._redis is not None:
            return bool(await self._redis.eval(
                "if redis.call('get',KEYS[1])==ARGV[1] then "
                "return redis.call('expire',KEYS[1],ARGV[2]) else return 0 end", 1, key, owner, ttl,
            ))
        if self._mem_get(key) != owner:
            return False
        await self.set(key, owner, ttl)
        return True

    async def compare_delete(self, key: str, expected: str) -> bool:
        if self._redis is not None:
            return bool(await self._redis.eval(
                "if redis.call('get',KEYS[1])==ARGV[1] then "
                "return redis.call('del',KEYS[1]) else return 0 end", 1, key, expected,
            ))
        if self._mem_get(key) != expected:
            return False
        await self.delete(key)
        return True


cache = Cache()
