"""A small in-process sliding-window rate limiter (docs/05 → Rate limits).

Good enough for one API process (MVP). With several processes, move the windows to Postgres or
Redis; the interface stays the same.
"""

from __future__ import annotations

import threading
import time
from collections import defaultdict, deque

from starlette.requests import Request


def client_ip(request: Request, trusted_hops: int) -> str:
    """The learner's IP for rate limits. Each trusted proxy appends the address it saw to
    X-Forwarded-For, so the client is the entry `trusted_hops` from the right; anything further
    left could be spoofed by the client and is ignored. Used in memory only, never stored or
    logged (docs/09)."""
    peer = request.client.host if request.client else "unknown"
    if trusted_hops <= 0:
        return peer
    hops = [h.strip() for h in request.headers.get("x-forwarded-for", "").split(",") if h.strip()]
    if len(hops) < trusted_hops:
        return peer
    return hops[-trusted_hops]


class RateLimiter:
    # S-01: every key ever seen (an IP, a guest) used to stay in memory; forget idle ones now
    # and then, so memory follows the active keys only.
    SWEEP_EVERY = 1024

    def __init__(self, limit: int, window_s: float) -> None:
        self.limit = limit
        self.window_s = window_s
        self._hits: dict[str, deque[float]] = defaultdict(deque)
        self._lock = threading.Lock()
        self._calls = 0

    def allow(self, *keys: str, now: float | None = None, limit: int | None = None) -> bool:
        """Record one hit for every key, but only if none of them is over the limit
        (`limit` overrides the default, e.g. from settings)."""
        cap = self.limit if limit is None else limit
        t = time.monotonic() if now is None else now
        with self._lock:
            self._calls += 1
            if self._calls % self.SWEEP_EVERY == 0:
                self._sweep(t)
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

    def sweep(self, now: float | None = None) -> None:
        """Forget keys whose window has passed."""
        with self._lock:
            self._sweep(time.monotonic() if now is None else now)

    def _sweep(self, t: float) -> None:
        for key in [k for k, w in self._hits.items() if not w or w[-1] <= t - self.window_s]:
            del self._hits[key]

    def keys_held(self) -> int:
        """How many keys are held (tests)."""
        with self._lock:
            return len(self._hits)
