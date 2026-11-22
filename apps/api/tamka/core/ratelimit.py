"""A small in-process sliding-window rate limiter (docs/05 → Rate limits).

Good enough for one API process (MVP). With several processes, move the windows to Postgres or
Redis; the interface stays the same.
"""

from __future__ import annotations

import threading
import time
from collections import defaultdict, deque


class RateLimiter:
    def __init__(self, limit: int, window_s: float) -> None:
        self.limit = limit
        self.window_s = window_s
        self._hits: dict[str, deque[float]] = defaultdict(deque)
        self._lock = threading.Lock()

    def allow(self, *keys: str, now: float | None = None, limit: int | None = None) -> bool:
        """Record one hit for every key, but only if none of them is over the limit
        (`limit` overrides the default, e.g. from settings)."""
        cap = self.limit if limit is None else limit
        t = time.monotonic() if now is None else now
        with self._lock:
            windows = [self._hits[k] for k in keys]
            for w in windows:
                while w and w[0] <= t - self.window_s:
                    w.popleft()
            if any(len(w) >= cap for w in windows):
                return False
            for w in windows:
                w.append(t)
            return True

    def reset(self) -> None:
        with self._lock:
            self._hits.clear()
