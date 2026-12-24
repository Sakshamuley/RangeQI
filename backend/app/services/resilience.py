"""
Resilience utilities for outbound HTTP calls (Phase 4):
  - Explicit httpx.Timeout configurations per service
  - Async retries with exponential backoff on transient transport/5xx errors
  - Short per-service CircuitBreaker to fail fast during upstream outages
"""

from __future__ import annotations

import asyncio
import logging
import threading
import time
from collections.abc import Awaitable, Callable
from typing import TypeVar

import httpx

logger = logging.getLogger(__name__)

T = TypeVar("T")


class CircuitBreakerOpenError(RuntimeError):
    """Raised when an upstream service circuit breaker is open."""


def safe_error_summary(exc: Exception) -> str:
    """
    Return a concise, user-safe error summary without leaking URLs, query strings,
    or API keys (e.g. OpenWeatherMap `appid`) into warnings, health JSON, or logs.
    """
    if isinstance(exc, CircuitBreakerOpenError):
        return "circuit breaker open — temporarily paused"
    if isinstance(exc, httpx.HTTPStatusError):
        code = exc.response.status_code if exc.response is not None else "error"
        return f"HTTP {code}"
    if isinstance(exc, httpx.TimeoutException):
        return "request timed out"
    if isinstance(exc, httpx.TransportError):
        return "network error"
    return type(exc).__name__


def _is_retryable(exc: Exception) -> bool:
    """Return True for transient network/timeout/5xx/429 errors."""
    if isinstance(exc, (httpx.TimeoutException, httpx.TransportError, ConnectionError, TimeoutError, OSError)):
        return True
    if isinstance(exc, httpx.HTTPStatusError):
        code = exc.response.status_code if exc.response is not None else 500
        return code >= 500 or code == 429
    return False


class CircuitBreaker:
    """
    Lightweight thread-safe circuit breaker.

    Opens after `failure_threshold` consecutive failed operations and remains open
    for `recovery_timeout_s` seconds before permitting a probe call.
    """

    def __init__(
        self,
        name: str,
        failure_threshold: int = 3,
        recovery_timeout_s: float = 30.0,
    ) -> None:
        self.name = name
        self.failure_threshold = failure_threshold
        self.recovery_timeout_s = recovery_timeout_s
        self._lock = threading.Lock()
        self._failures = 0
        self._opened_at: float | None = None

    @property
    def is_open(self) -> bool:
        with self._lock:
            if self._opened_at is None:
                return False
            if time.monotonic() - self._opened_at >= self.recovery_timeout_s:
                return False  # cooldown expired -> allow half-open probe
            return True

    @property
    def failure_count(self) -> int:
        with self._lock:
            return self._failures

    def check(self) -> None:
        with self._lock:
            if self._opened_at is not None:
                elapsed = time.monotonic() - self._opened_at
                if elapsed < self.recovery_timeout_s:
                    raise CircuitBreakerOpenError(
                        f"Circuit breaker open for '{self.name}' "
                        f"(retry in {self.recovery_timeout_s - elapsed:.1f}s)"
                    )

    def record_success(self) -> None:
        with self._lock:
            self._failures = 0
            self._opened_at = None

    def record_failure(self) -> None:
        with self._lock:
            self._failures += 1
            if self._failures >= self.failure_threshold:
                if self._opened_at is None:
                    logger.warning(
                        "Circuit breaker OPENED for '%s' after %d consecutive failures",
                        self.name, self._failures,
                    )
                self._opened_at = time.monotonic()

    def reset(self) -> None:
        with self._lock:
            self._failures = 0
            self._opened_at = None


# Explicit per-service timeouts & breakers
OSRM_TIMEOUT = httpx.Timeout(connect=5.0, read=15.0, write=10.0, pool=5.0)
ELEVATION_TIMEOUT = httpx.Timeout(connect=5.0, read=20.0, write=10.0, pool=5.0)
WEATHER_TIMEOUT = httpx.Timeout(connect=5.0, read=10.0, write=10.0, pool=5.0)
NOMINATIM_TIMEOUT = httpx.Timeout(connect=5.0, read=10.0, write=10.0, pool=5.0)

_BREAKERS_LOCK = threading.Lock()
_BREAKERS: dict[str, CircuitBreaker] = {}


def get_breaker(service_name: str) -> CircuitBreaker:
    with _BREAKERS_LOCK:
        if service_name not in _BREAKERS:
            _BREAKERS[service_name] = CircuitBreaker(service_name)
        return _BREAKERS[service_name]


def reset_all_breakers() -> None:
    """Reset all registered circuit breakers (useful between tests)."""
    with _BREAKERS_LOCK:
        for b in _BREAKERS.values():
            b.reset()


async def call_with_retry(
    service_name: str,
    fn: Callable[[], Awaitable[T]],
    *,
    max_attempts: int = 3,
    base_backoff_s: float = 0.1,
) -> T:
    """
    Execute async `fn()` protected by per-service CircuitBreaker + exponential backoff.

    One logical call counts as one failure on the circuit breaker if all attempts
    fail cleanly. Non-retryable exceptions (e.g. ValueError, 4xx HTTP errors)
    fail immediately without burning retries.
    """
    breaker = get_breaker(service_name)
    breaker.check()

    last_exc: Exception | None = None
    for attempt in range(1, max(max_attempts, 1) + 1):
        try:
            result = await fn()
            breaker.record_success()
            return result
        except Exception as exc:
            last_exc = exc
            if not _is_retryable(exc):
                # Do not trip circuit breaker on deterministic client/4xx/parse errors
                raise
            if attempt < max_attempts:
                delay = base_backoff_s * (2 ** (attempt - 1))
                logger.warning(
                    "%s call attempt %d/%d failed (%s); retrying in %.2fs",
                    service_name, attempt, max_attempts, safe_error_summary(exc), delay,
                )
                await asyncio.sleep(delay)

    breaker.record_failure()
    assert last_exc is not None
    raise last_exc
