"""
Passive in-memory tracker for last-known external service status.

Used by GET /api/health so health checks never make blocking network calls.
Statuses update whenever OSRM, Open-Elevation, or OpenWeatherMap calls run.
"""

from __future__ import annotations

import threading
from datetime import UTC, datetime
from typing import Literal

ServiceName = Literal["osrm", "elevation", "weather"]
ServiceHealth = Literal["unknown", "ok", "degraded"]

_LOCK = threading.Lock()
_STATUSES: dict[str, dict[str, str | bool | None]] = {
    "osrm": {
        "status": "unknown",
        "last_checked_at": None,
        "cached": False,
        "detail": "Not called yet since startup",
    },
    "elevation": {
        "status": "unknown",
        "last_checked_at": None,
        "cached": False,
        "detail": "Not called yet since startup",
    },
    "weather": {
        "status": "unknown",
        "last_checked_at": None,
        "cached": False,
        "detail": "Not called yet since startup",
    },
}


def record_service_status(
    service: ServiceName,
    status: ServiceHealth,
    detail: str | None = None,
    cached: bool = False,
) -> None:
    """Record the outcome of an external service call (no network I/O)."""
    with _LOCK:
        _STATUSES[service] = {
            "status": status,
            "last_checked_at": datetime.now(UTC).isoformat(),
            "cached": cached,
            "detail": detail,
        }


def get_all_service_statuses() -> dict[str, dict[str, str | bool | None]]:
    """Return a thread-safe snapshot of last-known statuses for all external services."""
    with _LOCK:
        return {k: dict(v) for k, v in _STATUSES.items()}
