"""In-process sliding-window rate limiter.

Adequate for a single API process. A multi-instance deployment needs a shared
store (e.g. Redis) — documented in docs/LIMITATIONS_AND_SECURITY.md.
"""

from __future__ import annotations

import threading
import time
from collections import defaultdict, deque

from app.config import get_settings


class RateLimiter:
    def __init__(self) -> None:
        self._hits: dict[str, deque[float]] = defaultdict(deque)
        self._lock = threading.Lock()

    def check(self, key: str, limit: int, window_s: float) -> tuple[bool, float]:
        """Return (allowed, retry_after_seconds)."""
        if not get_settings().rate_limit_enabled:
            return True, 0.0
        now = time.monotonic()
        with self._lock:
            q = self._hits[key]
            while q and now - q[0] > window_s:
                q.popleft()
            if len(q) >= limit:
                return False, max(0.0, window_s - (now - q[0]))
            q.append(now)
            return True, 0.0

    def reset(self) -> None:
        with self._lock:
            self._hits.clear()


limiter = RateLimiter()
