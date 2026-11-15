"""In-process sliding-window rate limiting, per client.

LIMITATION (multi-replica): counters live in each process's memory. With N API replicas behind a
load balancer a client can make up to ~N x the configured limit, counters reset on restart, and an
autoscaler changes the effective limit. For a hard global limit enforce it at the edge (ingress /
API gateway / WAF) or move the counters to a shared store such as Redis. See SECURITY.md.
"""

import math
import threading
import time
from collections import OrderedDict, deque
from collections.abc import Callable

from fastapi import HTTPException, Request, status

from app.metrics import RATE_LIMITED


class SlidingWindowLimiter:
    """Allow at most `limit` events per `window` seconds for each key."""

    def __init__(
        self,
        limit: int,
        window: float = 60.0,
        max_keys: int = 10_000,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.limit = limit
        self.window = window
        self.max_keys = max_keys
        self._clock = clock
        self._events: OrderedDict[str, deque[float]] = OrderedDict()
        self._lock = threading.Lock()

    def check(self, key: str) -> tuple[bool, float]:
        """Record an attempt. Returns (allowed, seconds_until_a_slot_frees)."""
        now = self._clock()
        cutoff = now - self.window
        with self._lock:
            events = self._events.get(key)
            if events is None:
                events = self._events[key] = deque()
                # Bound memory: evict the least recently seen clients.
                while len(self._events) > self.max_keys:
                    self._events.popitem(last=False)
            else:
                self._events.move_to_end(key)
            while events and events[0] <= cutoff:
                events.popleft()
            if len(events) >= self.limit:
                return False, max(0.0, events[0] + self.window - now)
            events.append(now)
            return True, 0.0


def client_key(request: Request, trust_forwarded_for: bool) -> str:
    """Identify the caller. By default the TCP peer address.

    With trust_forwarded_for the LAST X-Forwarded-For entry is used: that is the address the single
    trusted proxy in front of the API appended itself. Earlier entries are client-controlled and
    ignored. Only enable it when exactly one trusted proxy (the ingress controller) is in front.
    """
    if trust_forwarded_for:
        forwarded = request.headers.get("x-forwarded-for", "")
        last = forwarded.split(",")[-1].strip()
        if last:
            return last
    return request.client.host if request.client else "unknown"


def rate_limit(name: str) -> Callable[[Request], None]:
    """FastAPI dependency factory. `name` selects the limiter in app.state.limiters."""

    def dependency(request: Request) -> None:
        limiter: SlidingWindowLimiter | None = request.app.state.limiters.get(name)
        if limiter is None:
            return
        key = client_key(request, request.app.state.settings.rate_limit_trust_forwarded_for)
        allowed, retry_after = limiter.check(key)
        if not allowed:
            RATE_LIMITED.labels(name).inc()
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail="rate limit exceeded",
                headers={"Retry-After": str(max(1, math.ceil(retry_after)))},
            )

    return dependency
