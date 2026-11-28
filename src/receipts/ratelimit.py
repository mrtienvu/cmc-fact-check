"""A sliding one-minute rate limit per key (client IP for the API, hashed user id for the bot)."""

from __future__ import annotations

import time
from collections import defaultdict, deque

WINDOW_SECONDS = 60.0
PRUNE_ABOVE = 1024  # keys kept before idle ones are dropped (the web process runs for weeks)


class RateLimiter:
    """Sliding one-minute window per key."""

    def __init__(self, per_min: int) -> None:
        self.per_min = per_min
        self.hits: defaultdict[str, deque[float]] = defaultdict(deque)

    def allow(self, key: str, now: float | None = None) -> bool:
        """Record a hit and say whether it is within the limit."""
        now = time.monotonic() if now is None else now
        if len(self.hits) > PRUNE_ABOVE:
            self._prune(now)
        hits = self.hits[key]
        while hits and now - hits[0] >= WINDOW_SECONDS:
            hits.popleft()
        if len(hits) >= self.per_min:
            return False
        hits.append(now)
        return True

    def _prune(self, now: float) -> None:
        """Forget keys with no hit inside the window (their limit is fully reset anyway)."""
        idle = [k for k, h in self.hits.items() if not h or now - h[-1] >= WINDOW_SECONDS]
        for key in idle:
            del self.hits[key]
