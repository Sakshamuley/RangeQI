"""
Simple thread-safe sliding-window per-IP rate limiter (Phase 4).

Default limits (configurable via env or test overrides):
  - recommend / predict: 60 requests per 60 seconds per IP
  - geocode:             30 requests per 60 seconds per IP
"""

from __future__ import annotations

import os
import threading
import time
from collections import defaultdict, deque
from typing import Deque

from fastapi import HTTPException, Request


class SlidingWindowRateLimiter:
    """In-memory per-(ip, bucket) sliding-window rate limiter."""

    def __init__(self, max_requests: int = 60, window_seconds: int = 60) -> None:
        self.max_requests = max_requests
        self.window_seconds = window_seconds
        self._lock = threading.Lock()
        self._hits: dict[tuple[str, str], Deque[float]] = defaultdict(deque)

    def configure(self, max_requests: int, window_seconds: int | None = None) -> None:
        with self._lock:
            self.max_requests = max_requests
            if window_seconds is not None:
                self.window_seconds = window_seconds

    def reset(self) -> None:
        with self._lock:
            self._hits.clear()

    def check(self, key_ip: str, bucket: str) -> None:
        """Raise HTTP 429 if `(key_ip, bucket)` exceeded `max_requests` in the window."""
        now = time.monotonic()
        cutoff = now - self.window_seconds
        k = (key_ip, bucket)
        with self._lock:
            q = self._hits[k]
            while q and q[0] <= cutoff:
                q.popleft()
            if len(q) >= self.max_requests:
                retry_after = max(1, int(self.window_seconds - (now - q[0])) + 1)
                raise HTTPException(
                    status_code=429,
                    detail=f"Rate limit exceeded for {bucket}. Try again in {retry_after}s.",
                    headers={"Retry-After": str(retry_after)},
                )
            q.append(now)


def get_client_ip(request: Request) -> str:
    """Extract client IP from X-Forwarded-For or socket peer address."""
    xff = request.headers.get("X-Forwarded-For", "").strip()
    if xff:
        return xff.split(",")[0].strip() or "unknown"
    if request.client and request.client.host:
        return request.client.host
    return "unknown"


_DEFAULT_WINDOW_S = int(os.getenv("RATE_LIMIT_WINDOW_S", "60"))
_DEFAULT_MAX_REQ = int(os.getenv("RATE_LIMIT_MAX_REQUESTS", "60"))
_DEFAULT_GEO_MAX = int(os.getenv("RATE_LIMIT_GEOCODE_MAX", "30"))

recommend_limiter = SlidingWindowRateLimiter(max_requests=_DEFAULT_MAX_REQ, window_seconds=_DEFAULT_WINDOW_S)
geocode_limiter = SlidingWindowRateLimiter(max_requests=_DEFAULT_GEO_MAX, window_seconds=_DEFAULT_WINDOW_S)


def limit_recommend(request: Request) -> None:
    recommend_limiter.check(get_client_ip(request), "recommend")


def limit_predict(request: Request) -> None:
    recommend_limiter.check(get_client_ip(request), "predict")


def limit_geocode(request: Request) -> None:
    geocode_limiter.check(get_client_ip(request), "geocode")


def reset_all_limiters() -> None:
    recommend_limiter.reset()
    geocode_limiter.reset()
