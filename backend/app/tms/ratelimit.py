"""Token-bucket rate limiting for the TMS (30 requests/min/key).

`DBRateLimiter` keeps the bucket in the database so every serverless instance
(Vercel can run many at once) draws from the same budget. `MemoryRateLimiter`
is used by unit tests.
"""
from __future__ import annotations

import threading
import time
from typing import Callable, Protocol

from sqlalchemy import select

from ..config import settings


class RateLimitTimeout(Exception):
    pass


class RateLimiter(Protocol):
    def acquire(self, key: str, deadline: float) -> None: ...
    def block(self, key: str, seconds: float) -> None: ...


class _BucketMath:
    def __init__(self, rate_per_min: int, capacity: int):
        self.rate = rate_per_min / 60.0  # tokens per second
        self.capacity = float(capacity)

    def refill(self, tokens: float, updated: float, now: float) -> float:
        return min(self.capacity, tokens + max(0.0, now - updated) * self.rate)


class MemoryRateLimiter:
    def __init__(self, rate_per_min: int | None = None, capacity: int = 10,
                 clock: Callable[[], float] = time.monotonic, sleep: Callable[[float], None] = time.sleep):
        self.math = _BucketMath(rate_per_min or settings.tms_rate_per_min, capacity)
        self.clock, self.sleep = clock, sleep
        self._state: dict[str, list[float]] = {}  # key -> [tokens, updated, blocked_until]
        self._lock = threading.Lock()

    def acquire(self, key: str, deadline: float) -> None:
        while True:
            with self._lock:
                now = self.clock()
                st = self._state.setdefault(key, [self.math.capacity, now, 0.0])
                st[0] = self.math.refill(st[0], st[1], now)
                st[1] = now
                if now >= st[2] and st[0] >= 1:
                    st[0] -= 1
                    return
                wait = max(st[2] - now, (1 - st[0]) / self.math.rate)
            if self.clock() + wait > deadline:
                raise RateLimitTimeout(f"rate limit wait {wait:.1f}s exceeds budget")
            self.sleep(wait)

    def block(self, key: str, seconds: float) -> None:
        with self._lock:
            now = self.clock()
            st = self._state.setdefault(key, [0.0, now, 0.0])
            st[0] = 0.0
            st[2] = max(st[2], now + seconds)


class DBRateLimiter:
    _local_lock = threading.Lock()  # SQLite has no SELECT ... FOR UPDATE

    def __init__(self, rate_per_min: int | None = None, capacity: int = 10,
                 sleep: Callable[[float], None] = time.sleep):
        self.math = _BucketMath(rate_per_min or settings.tms_rate_per_min, capacity)
        self.sleep = sleep

    def _try(self, key: str) -> float:
        """Take a token if possible. Returns 0 on success, else seconds to wait."""
        from ..db import session_scope
        from ..models import RateBucket

        with self._local_lock, session_scope() as s:
            now = time.time()
            row = s.execute(select(RateBucket).where(RateBucket.key_hash == key).with_for_update()).scalar_one_or_none()
            if row is None:
                row = RateBucket(key_hash=key, tokens=self.math.capacity, updated_at=now, blocked_until=0.0)
                s.add(row)
            row.tokens = self.math.refill(row.tokens, row.updated_at, now)
            row.updated_at = now
            if now >= (row.blocked_until or 0) and row.tokens >= 1:
                row.tokens -= 1
                return 0.0
            return max((row.blocked_until or 0) - now, (1 - row.tokens) / self.math.rate, 0.05)

    def acquire(self, key: str, deadline: float) -> None:
        while True:
            wait = self._try(key)
            if wait <= 0:
                return
            if time.time() + wait > deadline:
                raise RateLimitTimeout(f"rate limit wait {wait:.1f}s exceeds budget")
            self.sleep(wait)

    def block(self, key: str, seconds: float) -> None:
        from ..db import session_scope
        from ..models import RateBucket

        with self._local_lock, session_scope() as s:
            now = time.time()
            row = s.execute(select(RateBucket).where(RateBucket.key_hash == key).with_for_update()).scalar_one_or_none()
            if row is None:
                row = RateBucket(key_hash=key, tokens=0.0, updated_at=now, blocked_until=0.0)
                s.add(row)
            row.tokens = 0.0
            row.updated_at = now
            row.blocked_until = max(row.blocked_until or 0, now + seconds)


_shared_memory_limiter: MemoryRateLimiter | None = None


def default_limiter() -> RateLimiter:
    """Postgres: shared DB bucket (all serverless instances). SQLite: one in-process bucket,
    because SQLite allows a single writer and the request's own transaction holds it."""
    global _shared_memory_limiter
    if settings.database_url.startswith("sqlite"):
        if _shared_memory_limiter is None:
            _shared_memory_limiter = MemoryRateLimiter()
        return _shared_memory_limiter
    return DBRateLimiter()
