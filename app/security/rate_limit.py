"""In-memory fixed-window rate limiting.

Per-client limits (per minute and per UTC day) are keyed by the salted IP hash.
A global per-UTC-day counter caps paid LLM calls across all clients.

Counters live in process memory: they reset on restart and are not shared
between workers or instances. Run a single worker, or move to Redis.
"""

from __future__ import annotations

import math
import threading
import time
from collections.abc import Callable
from typing import Literal

Scope = Literal["client", "global"]
DAY_S = 86_400
MINUTE_S = 60


class RateLimitExceeded(Exception):
    def __init__(self, scope: Scope, retry_after: int) -> None:
        super().__init__(f"{scope} rate limit exceeded")
        self.scope = scope
        self.retry_after = retry_after


class _Window:
    """Counts per key within the current fixed window; older windows are dropped."""

    def __init__(self, limit: int, size_s: int) -> None:
        self.limit = limit
        self.size_s = size_s
        self._index = -1
        self._counts: dict[str, int] = {}

    def _roll(self, now: float) -> None:
        index = int(now // self.size_s)
        if index != self._index:
            self._index = index
            self._counts.clear()

    def full(self, key: str, now: float) -> bool:
        self._roll(now)
        return self._counts.get(key, 0) >= self.limit

    def add(self, key: str, now: float) -> None:
        self._roll(now)
        self._counts[key] = self._counts.get(key, 0) + 1

    def retry_after(self, now: float) -> int:
        return max(1, math.ceil((int(now // self.size_s) + 1) * self.size_s - now))


class RateLimiter:
    _GLOBAL = "__global__"

    def __init__(
        self,
        per_minute: int,
        per_day: int,
        global_daily_cap: int,
        clock: Callable[[], float] = time.time,
    ) -> None:
        self._client_windows = [_Window(per_minute, MINUTE_S), _Window(per_day, DAY_S)]
        self._global = _Window(global_daily_cap, DAY_S)
        self._clock = clock
        self._lock = threading.Lock()

    def hit_client(self, key: str) -> None:
        """Count one request for ``key``; raise without counting if any window is full."""
        with self._lock:
            now = self._clock()
            for window in self._client_windows:
                if window.full(key, now):
                    raise RateLimitExceeded("client", window.retry_after(now))
            for window in self._client_windows:
                window.add(key, now)

    def ensure_llm_budget(self) -> None:
        """Raise if the global daily LLM budget is spent (does not consume it)."""
        with self._lock:
            now = self._clock()
            if self._global.full(self._GLOBAL, now):
                raise RateLimitExceeded("global", self._global.retry_after(now))

    def consume_llm_call(self) -> None:
        """Atomically check and count one LLM call against the global daily cap."""
        with self._lock:
            now = self._clock()
            if self._global.full(self._GLOBAL, now):
                raise RateLimitExceeded("global", self._global.retry_after(now))
            self._global.add(self._GLOBAL, now)
