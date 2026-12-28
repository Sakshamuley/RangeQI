"""
Validation data loaders, fixed benchmark scenario, and calibrated config readers
(zero web or database imports).
"""
from __future__ import annotations

import csv
import json
from pathlib import Path
from typing import Any

from app.core.ev_catalog import load_ev_specs
from app.core.physics_config import PhysicsConfig
from app.core.simulator import EVSpecs, simulate_energy_simple

DATA_DIR = Path(__file__).resolve().parents[3] / "data"
VALIDATION_CSV = DATA_DIR / "validation_cases.csv"
VALIDATION_JSON = DATA_DIR / "validation_results.json"
CALIBRATED_PARAMS_JSON = DATA_DIR / "calibrated_params.json"

EV_SPECS: dict[str, dict[str, float]] = load_ev_specs()

DEFAULT_USABLE_BATTERY_FRACTION = 0.95

SCENARIO: dict[str, Any] = {
    "description": (
        "50% city (avg 35 km/h, urban stops) + 50% highway (avg 80 km/h, highway stops); "
        "flat road; 28 degrees C; 2 occupants; AC on"
    ),
    "city_speed_kmh": 35.0,
    "highway_speed_kmh": 80.0,
    "city_fraction": 0.50,
    "temperature_c": 28.0,
    "num_passengers": 2,
    "ac_on": True,
    "elevation_gain_m": 0.0,
    "elevation_loss_m": 0.0,
    "distance_per_leg_km": 50.0,
}

CALIBRATION_CASES = {
    "MG Comet EV",
    "Tata Tiago EV 24 kWh",
    "Tata Nexon EV 45 kWh",
    "Tata Curvv EV",
    "Tata Harrier EV AWD",
}


def _predict_wh_per_km(
    ev_name: str,
    config: PhysicsConfig,
    city_fraction: float | None = None,
) -> float:
    """Predict Wh/km for a single EV using the fixed scenario."""
    specs = load_ev_specs()[ev_name]
    ev = EVSpecs(**specs)
    d = float(SCENARIO["distance_per_leg_km"])
    t = float(SCENARIO["temperature_c"])
    n = int(SCENARIO["num_passengers"])
    ac = bool(SCENARIO["ac_on"])
    gain = float(SCENARIO["elevation_gain_m"])
    loss = float(SCENARIO["elevation_loss_m"])
    cf = float(SCENARIO["city_fraction"]) if city_fraction is None else float(city_fraction)

    city = simulate_energy_simple(
        ev, d, gain, loss,
        avg_speed_kmh=float(SCENARIO["city_speed_kmh"]),
        temperature_c=t, num_passengers=n, ac_on=ac,
        config=config,
    )
    hw = simulate_energy_simple(
        ev, d, gain, loss,
        avg_speed_kmh=float(SCENARIO["highway_speed_kmh"]),
        temperature_c=t, num_passengers=n, ac_on=ac,
        config=config,
    )
    hw_fraction = 1.0 - cf
    return cf * city.total_wh_per_km + hw_fraction * hw.total_wh_per_km


def _is_cross_check(row: dict[str, str]) -> bool:
    """Return True if a validation CSV row is a cross-check (not an Autocar validation row)."""
    case_type = (row.get("case_type") or "").strip().lower()
    if case_type:
        return case_type == "cross_check"
    return (row.get("set") or "").strip().lower() == "cross_check"


def _resolve_usable_battery_kwh(
    ev_name: str,
    battery_kwh: float,
    ev_specs: dict[str, dict[str, float]],
) -> float:
    """Return usable battery kWh from EV specs; raise clearly if the EV is missing."""
    if ev_name not in ev_specs:
        raise ValueError(
            f"Validation EV '{ev_name}' is missing from ev_models_seed.csv specs. "
            "Add the EV to backend/data/ev_models_seed.csv before running validation."
        )
    usable = ev_specs[ev_name].get("usable_battery_kwh")
    if usable is None:
        return battery_kwh * DEFAULT_USABLE_BATTERY_FRACTION
    return float(usable)


def _load_validation_cases(csv_path: Path | None = None) -> list[dict]:
    """
    Read validation rows (excluding cross-checks) from validation_cases.csv on the
    usable-battery basis so calibration and validation match `simulator.range_km(ev, wh_per_km)`.
    """
    path = csv_path or VALIDATION_CSV
    ev_specs = load_ev_specs()
    cases = []
    with open(path, newline="", encoding="utf-8") as f:
        for row in csv.DictReader(f):
            if _is_cross_check(row):
                continue
            ev_name = row["ev_name"].strip()
            claimed_km = float(row["midc_claimed_km"])
            battery_kwh = float(row["battery_kwh"])
            if battery_kwh <= 0:
                raise ValueError(f"{ev_name}: battery_kwh must be > 0, got {battery_kwh}")
            km_per_kwh_raw = (row.get("km_per_kwh") or "").strip()
            if not km_per_kwh_raw:
                raise ValueError(
                    f"{ev_name}: validation row requires 'km_per_kwh' to derive usable-basis Wh/km"
                )
            km_per_kwh = float(km_per_kwh_raw)
            if km_per_kwh <= 0:
                raise ValueError(f"{ev_name}: km_per_kwh must be > 0, got {km_per_kwh}")
            tested_km = float(row["tested_km"]) if (row.get("tested_km") or "").strip() else None
            usable_kwh = _resolve_usable_battery_kwh(ev_name, battery_kwh, ev_specs)
            wh_per_km = (usable_kwh / battery_kwh) * (1000.0 / km_per_kwh)
            cases.append({
                "ev_name": ev_name,
                "battery_kwh": battery_kwh,
                "usable_battery_kwh": usable_kwh,
                "battery_basis": "usable",
                "measured_wh_per_km": wh_per_km,
                "claimed_km": claimed_km,
                "tested_km": tested_km,
                "km_per_kwh": km_per_kwh,
                "set": row["set"],
                "case_type": (row.get("case_type") or "validation").strip(),
                "source": (row.get("source") or "").strip(),
                "source_url": row["source_url"],
                "data_verified": row.get("data_verified", "false").strip().lower() == "true",
            })
    return cases


def _load_gaadify_case(csv_path: Path | None = None) -> dict:
    """Read the Gaadify Tiago EV cross-check row from validation_cases.csv (usable-battery basis)."""
    path = csv_path or VALIDATION_CSV
    ev_specs = load_ev_specs()
    target: dict[str, str] | None = None
    fallback_row: dict[str, str] | None = None
    with open(path, newline="", encoding="utf-8") as f:
        for row in csv.DictReader(f):
            if not _is_cross_check(row):
                continue
            source = (row.get("source") or "").strip().lower()
            if source == "gaadify":
                target = row
                break
            if fallback_row is None:
                fallback_row = row
    if target is None:
        target = fallback_row
    if target is None:
        raise ValueError(f"Cross-check row not found in {path}")
    base_name = target["ev_name"].split("[", 1)[0].strip()
    battery_kwh = float(target["battery_kwh"])
    tested_km = float(target["tested_km"])
    usable_kwh = _resolve_usable_battery_kwh(base_name, battery_kwh, ev_specs)
    wh_per_km = usable_kwh * 1000.0 / tested_km
    return {
        "ev_name": base_name,
        "battery_kwh": battery_kwh,
        "usable_battery_kwh": usable_kwh,
        "battery_basis": "usable",
        "tested_km": tested_km,
        "measured_wh_per_km": wh_per_km,
        "source": (target.get("source") or "Gaadify").strip(),
        "case_type": (target.get("case_type") or "cross_check").strip(),
        "source_url": target["source_url"],
    }


def check_missing_independent_sources(csv_path: Path | None = None) -> list[str]:
    """Return ev_names (validation rows, excluding cross-checks) with empty 'independent_source_url'."""
    path = csv_path or VALIDATION_CSV
    missing: list[str] = []
    with open(path, newline="", encoding="utf-8") as f:
        for row in csv.DictReader(f):
            if _is_cross_check(row):
                continue
            url = row.get("independent_source_url", "").strip()
            if not url:
                missing.append(row["ev_name"])
    return missing


def load_calibrated_params(calib_path: Path | None = None) -> dict:
    """Load calibrated_params.json and return the dict."""
    path = calib_path or CALIBRATED_PARAMS_JSON
    if not path.exists():
        raise FileNotFoundError(
            f"calibrated_params.json not found at {path}. "
            "Run the validation step (python -m app.cli validate) first."
        )
    with open(path, encoding="utf-8") as fh:
        return json.load(fh)


def load_calibrated_config(calib_path: Path | None = None) -> PhysicsConfig:
    """Return a PhysicsConfig built from calibrated_params.json."""
    params = load_calibrated_params(calib_path)
    return PhysicsConfig(
        p_aux_kw=params["p_aux_kw"],
        eta_regen=params["eta_regen"],
    )
