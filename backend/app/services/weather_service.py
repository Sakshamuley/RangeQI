"""
Weather service with OpenWeatherMap integration and seasonal fallback.

Reads OPENWEATHER_API_KEY from the environment (via load_dotenv in main.py).
When the key is absent or the API call fails, falls back to season-average
temperatures and sets a visible fallback flag.

Season averages are representative of North/West India plains:
  summer (Apr–Jun): 38 °C
  monsoon (Jul–Sep): 28 °C
  autumn (Oct):      24 °C
  winter (Nov–Feb):  18 °C
  spring (Mar):      26 °C
"""

from __future__ import annotations

import logging
import math
import os
from datetime import date, datetime, timedelta, timezone
from typing import Any

import httpx

from app.services.resilience import WEATHER_TIMEOUT, call_with_retry, safe_error_summary

logger = logging.getLogger(__name__)

OPENWEATHER_URL = "https://api.openweathermap.org/data/2.5/weather"
_IST = timezone(timedelta(hours=5, minutes=30))

SEASON_TEMPS: dict[str, float] = {
    "summer": 38.0,
    "monsoon": 28.0,
    "autumn": 24.0,
    "winter": 18.0,
    "spring": 26.0,
}
DEFAULT_TEMPERATURE_C = 30.0


def current_india_season(dt: date | datetime | None = None) -> str:
    """Return India's meteorological season for `dt` (or current IST date when omitted)."""
    ref = dt if dt is not None else datetime.now(_IST)
    month = ref.month
    if month in (11, 12, 1, 2):
        return "winter"
    if month == 3:
        return "spring"
    if month in (4, 5, 6):
        return "summer"
    if month in (7, 8, 9):
        return "monsoon"
    return "autumn"


# ── Pure wind & bearing helpers ──────────────────────────────────────────────

def route_bearing_deg(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Initial forward compass bearing (0..360 deg, 0=North, 90=East) from start to end."""
    phi1 = math.radians(lat1)
    phi2 = math.radians(lat2)
    dlon = math.radians(lon2 - lon1)
    y = math.sin(dlon) * math.cos(phi2)
    x = math.cos(phi1) * math.sin(phi2) - math.sin(phi1) * math.cos(phi2) * math.cos(dlon)
    if abs(x) < 1e-12 and abs(y) < 1e-12:
        return 0.0
    bearing = math.degrees(math.atan2(y, x))
    return (bearing + 360.0) % 360.0


def compute_headwind_mps(
    wind_speed_mps: float | None,
    wind_from_deg: float | None,
    route_bearing: float,
) -> float:
    """
    Project ambient wind vector onto vehicle heading to yield headwind component (m/s).

    OpenWeatherMap wind.deg follows the meteorological convention (direction wind is
    blowing FROM, clockwise from North: 0=North, 90=East, 180=South, 270=West).
    When wind blows FROM the direction the vehicle is heading TO (wind_from_deg ==
    route_bearing), cos(0) = +1 gives full headwind (+wind_speed_mps).
    Returns 0.0 when wind speed is absent/zero. If wind_from_deg is None while speed
    is given, treats wind_speed_mps as a direct headwind (+speed) if positive or 0.0.
    """
    if wind_speed_mps is None or float(wind_speed_mps) <= 0.0:
        return 0.0
    spd = float(wind_speed_mps)
    if wind_from_deg is None:
        return round(spd, 3)
    diff_rad = math.radians(float(wind_from_deg) - float(route_bearing))
    return round(spd * math.cos(diff_rad), 3)


# ── Thin HTTP wrapper ─────────────────────────────────────────────────────────

async def _weather_get(url: str, params: dict) -> dict:
    """Fetch OpenWeatherMap data with explicit timeout. Isolated for monkeypatching in tests."""
    async with httpx.AsyncClient(timeout=WEATHER_TIMEOUT) as client:
        resp = await client.get(url, params=params)
        resp.raise_for_status()
        return resp.json()


# ── Public API ────────────────────────────────────────────────────────────────

async def fetch_temperature(
    lat: float,
    lon: float,
    season: str | None = None,
) -> dict[str, Any]:
    """
    Fetch current ambient temperature for a location.

    Priority:
      1. OpenWeatherMap live reading (if OPENWEATHER_API_KEY is set), with retries + breaker
      2. Season-average fallback using `season` if explicitly given, otherwise
         the current India season at search time (`current_india_season()`).

    Returns dict with keys:
      temperature_c (float)
      api_used (bool)
      fallback (bool)
      fallback_reason (str | None)
    """
    resolved_season = season.strip() if season and season.strip() else current_india_season()
    api_key = os.getenv("OPENWEATHER_API_KEY", "").strip()

    if api_key:
        try:
            params = {"lat": lat, "lon": lon, "appid": api_key, "units": "metric"}
            data = await call_with_retry(
                "weather", lambda: _weather_get(OPENWEATHER_URL, params)
            )
            temp = float(data["main"]["temp"])
            wind = data.get("wind") or {}
            wind_speed = round(float(wind["speed"]), 2) if wind.get("speed") is not None else 0.0
            wind_deg = round(float(wind["deg"]), 1) if wind.get("deg") is not None else None
            logger.info(
                "OpenWeatherMap: %.1f °C, wind %.1f m/s @ %s° at (%.3f, %.3f)",
                temp, wind_speed, wind_deg, lat, lon,
            )
            from app.services.service_status import record_service_status
            record_service_status("weather", "ok", f"OpenWeatherMap reading {round(temp, 1)} C")
            return {
                "temperature_c": round(temp, 1),
                "wind_speed_mps": wind_speed,
                "wind_direction_deg": wind_deg,
                "api_used": True,
                "fallback": False,
                "fallback_reason": None,
            }
        except Exception as exc:
            summary = safe_error_summary(exc)
            logger.warning("OpenWeatherMap failed (%s)", summary)
            reason = (
                f"Weather service unavailable ({summary}). "
                f"Using season-average temperature for '{resolved_season}'."
            )
    else:
        reason = (
            "OPENWEATHER_API_KEY not set. "
            f"Using season-average temperature for '{resolved_season}' "
            "(set the key in backend/.env for live data)."
        )

    from app.services.service_status import record_service_status
    record_service_status("weather", "degraded", reason)
    temp = SEASON_TEMPS.get(resolved_season, DEFAULT_TEMPERATURE_C)
    return {
        "temperature_c": temp,
        "wind_speed_mps": 0.0,
        "wind_direction_deg": None,
        "api_used": False,
        "fallback": True,
        "fallback_reason": reason,
    }
