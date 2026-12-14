"""
ML inference: predict p10/p50/p90 Wh/km for a given (EV, trip) scenario.

The predictor loads the three quantile models trained in train.py.
If the model files are absent, it falls back to the physics model
(simulate_energy_simple at the calibrated config) and sets a warning flag.

Note: the ML layer is a fast emulator of the physics model trained on
simulated data.  The p10–p90 band reflects assumed parameter uncertainty only
(see docs/ASSUMPTIONS.md).  Accuracy against road tests is in
validation_results.json (Phase 4).
"""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Optional

import numpy as np

from app.physics_config import PhysicsConfig
from app.simulator import EVSpecs, SegmentData, simulate_energy, simulate_energy_simple
from app.ml.metadata import check_artifact_staleness, load_model_metadata
from app.ml.train import FEATURE_COLS, MODELS_DIR

logger = logging.getLogger(__name__)

# Calibrated config loaded from data/calibrated_params.json at import time.
# NEVER hard-code p_aux_kw or eta_regen here.
# Falls back to PhysicsConfig defaults only if the JSON is missing (startup order issue).
def _load_calib_config() -> PhysicsConfig:
    """Load calibrated PhysicsConfig from JSON; fall back to defaults with a warning."""
    try:
        from app.validation import load_calibrated_config  # noqa: PLC0415
        return load_calibrated_config()
    except FileNotFoundError as exc:
        logger.warning(
            "calibrated_params.json not found (%s); using PhysicsConfig defaults "
            "for physics fallback.  Run validation first.", exc
        )
        return PhysicsConfig()

_CALIBRATED_CONFIG: PhysicsConfig = _load_calib_config()


@dataclass
class QuantilePrediction:
    """p10/p50/p90 Wh/km prediction for a single (EV, trip) scenario."""
    p10_wh_per_km: float
    p50_wh_per_km: float
    p90_wh_per_km: float
    source: str = "ml"                  # "ml" | "physics_fallback"
    warnings: list[str] = field(default_factory=list)


class QuantilePredictor:
    """
    Loads and wraps the three quantile models from MODELS_DIR.
    Supports both ML_TARGET = "energy" and "ratio" plus optional conformal
    quantile regression widening from conformal_thresholds.json.
    Thread-safe after __init__ (models are read-only at inference).
    """

    def __init__(self) -> None:
        self._models: Optional[dict] = None
        self._meta: dict = {"ml_target": "energy"}
        self._artifact_metadata: Optional[dict] = None
        self._is_stale: bool = False
        self._stale_reasons: list[str] = []
        self._load_error: Optional[str] = None
        self._try_load()

    def _try_load(self) -> None:
        path = MODELS_DIR / "quantile_models.joblib"
        if not path.exists():
            self._load_error = (
                f"Model file not found: {path}. "
                "Run 'python -m app.cli train' to generate artifacts; serving physics fallback."
            )
            logger.warning(self._load_error)
            return
        try:
            import joblib
            self._models = joblib.load(path)
            meta_path = MODELS_DIR / "conformal_thresholds.json"
            if meta_path.exists():
                with open(meta_path, encoding="utf-8") as fh:
                    self._meta = json.load(fh)
            self._artifact_metadata = load_model_metadata(MODELS_DIR)
            self._is_stale, self._stale_reasons = check_artifact_staleness(self._artifact_metadata)
            if self._is_stale:
                self._load_error = (
                    "ML artifacts are stale ("
                    + "; ".join(self._stale_reasons)
                    + "). Run 'python -m app.cli generate-data && python -m app.cli train'; "
                    "serving documented physics fallback."
                )
                logger.warning(self._load_error)
            else:
                logger.info(
                    "Quantile models loaded from %s (version=%s, ml_target=%s)",
                    path,
                    self.version,
                    self._meta.get("ml_target", "energy"),
                )
        except Exception as exc:
            self._models = None
            self._load_error = f"Failed to load models: {exc}"
            logger.warning(self._load_error)

    @property
    def is_loaded(self) -> bool:
        """True if model weights loaded from disk (even if stale)."""
        return self._models is not None

    @property
    def is_stale(self) -> bool:
        """True if loaded model metadata is missing or mismatches current EV_SPECS / calibrated_params."""
        return self._is_stale

    @property
    def stale_reasons(self) -> list[str]:
        return list(self._stale_reasons)

    @property
    def is_ready(self) -> bool:
        """True only when models are loaded AND fresh (not stale)."""
        return self._models is not None and not self._is_stale

    @property
    def artifact_metadata(self) -> Optional[dict]:
        return dict(self._artifact_metadata) if self._artifact_metadata else None

    @property
    def version(self) -> Optional[str]:
        if self._artifact_metadata and self._artifact_metadata.get("version"):
            return str(self._artifact_metadata["version"])
        if self._meta.get("model_version"):
            return str(self._meta["model_version"])
        return None

    @property
    def ml_target(self) -> str:
        return self._meta.get("ml_target", "energy")

    def _nominal_e0(
        self,
        ev: EVSpecs,
        distance_km: float,
        elevation_gain_m: float,
        elevation_loss_m: float,
        avg_speed_kmh: float,
        temperature_c: float,
        num_passengers: int,
        ac_on: bool,
        driving_style: str,
        headwind_mps: float = 0.0,
        luggage_kg: float = 0.0,
        segments: Optional[list[SegmentData]] = None,
    ) -> float:
        eff_cfg = replace(_CALIBRATED_CONFIG, v_wind_mps=float(headwind_mps))
        if segments:
            res = simulate_energy(
                ev=ev,
                segments=segments,
                avg_speed_kmh=avg_speed_kmh,
                temperature_c=temperature_c,
                driving_style=driving_style,  # type: ignore[arg-type]
                num_passengers=num_passengers,
                ac_on=ac_on,
                luggage_kg=luggage_kg,
                config=eff_cfg,
            )
        else:
            res = simulate_energy_simple(
                ev=ev,
                distance_km=distance_km,
                elevation_gain_m=elevation_gain_m,
                elevation_loss_m=elevation_loss_m,
                avg_speed_kmh=avg_speed_kmh,
                temperature_c=temperature_c,
                driving_style=driving_style,  # type: ignore[arg-type]
                num_passengers=num_passengers,
                ac_on=ac_on,
                luggage_kg=luggage_kg,
                config=eff_cfg,
            )
        return max(float(res.total_wh_per_km), 1.0)

    def predict_batch(
        self,
        evs: list[EVSpecs],
        distance_km: float,
        mean_gradient_mpkm: float,
        elevation_gain_per_km: float,
        elevation_loss_per_km: float,
        avg_speed_kmh: float,
        highway_fraction: float,
        temperature_c: float,
        num_passengers: int,
        ac_on: bool,
        driving_style: str = "normal",
        elevation_gain_m: float = 0.0,
        elevation_loss_m: float = 0.0,
        apply_conformal: Optional[bool] = None,
        urban_fraction: Optional[float] = None,
        mixed_fraction: Optional[float] = None,
        speed_std_kmh: float = 0.0,
        headwind_mps: float = 0.0,
        luggage_kg: float = 0.0,
        segments: Optional[list[SegmentData]] = None,
    ) -> tuple[list[float], list[float], list[float], str, list[str]]:
        """
        Vectorised batch prediction for N candidate EVs sharing trip features.
        Handles both energy and ratio targets, plus optional conformal widening.
        Returns (p10s, p50s, p90s, source, warnings).
        """
        if not evs:
            return [], [], [], ("ml" if self.is_ready else "physics_fallback"), []

        gain_m = elevation_gain_m or elevation_gain_per_km * distance_km
        loss_m = elevation_loss_m or elevation_loss_per_km * distance_km
        style_code = {"calm": 0, "normal": 1, "aggressive": 2}.get(driving_style, 1)

        if urban_fraction is None:
            urban_frac = 1.0 if avg_speed_kmh < 50.0 else max(0.0, 1.0 - float(highway_fraction))
        else:
            urban_frac = float(urban_fraction)
        if mixed_fraction is None:
            mixed_frac = max(0.0, 1.0 - float(highway_fraction) - urban_frac)
        else:
            mixed_frac = float(mixed_fraction)

        if self.is_ready:
            mode = self.ml_target
            rows = []
            e0_list: list[float] = []
            for ev in evs:
                row = [
                    ev.battery_capacity_kwh,
                    ev.usable_battery_kwh,
                    ev.kerb_weight_kg,
                    ev.drag_coefficient,
                    ev.frontal_area_m2,
                    ev.motor_power_kw,
                    distance_km,
                    mean_gradient_mpkm,
                    elevation_gain_per_km,
                    elevation_loss_per_km,
                    avg_speed_kmh,
                    highway_fraction,
                    urban_frac,
                    mixed_frac,
                    float(speed_std_kmh),
                    temperature_c,
                    float(headwind_mps),
                    num_passengers,
                    int(ac_on),
                    style_code,
                ]
                if mode == "ratio":
                    e0 = self._nominal_e0(
                        ev, distance_km, gain_m, loss_m, avg_speed_kmh,
                        temperature_c, num_passengers, ac_on, driving_style,
                        headwind_mps=headwind_mps, luggage_kg=luggage_kg, segments=segments,
                    )
                    e0_list.append(e0)
                    row.append(e0)
                rows.append(row)

            X = np.asarray(rows, dtype=float)
            p10_arr = np.asarray(self._models["p10"].predict(X), dtype=float)
            p50_arr = np.asarray(self._models["p50"].predict(X), dtype=float)
            p90_arr = np.asarray(self._models["p90"].predict(X), dtype=float)

            p10_arr = np.minimum(p10_arr, p50_arr)
            p90_arr = np.maximum(p90_arr, p50_arr)

            use_conf = (
                bool(self._meta.get("apply_conformal", False))
                if apply_conformal is None
                else bool(apply_conformal)
            )
            if use_conf:
                q_sym = self._meta.get("q_symmetric_widen")
                if q_sym is not None:
                    q_sym_f = float(q_sym)
                    p10_arr = p10_arr - q_sym_f
                    p90_arr = p90_arr + q_sym_f
                    p10_arr = np.minimum(p10_arr, p50_arr)
                    p90_arr = np.maximum(p90_arr, p50_arr)

            if mode == "ratio":
                e0_arr = np.asarray(e0_list, dtype=float)
                p10_arr = np.maximum(p10_arr * e0_arr, 1.0)
                p50_arr = np.maximum(p50_arr * e0_arr, 1.0)
                p90_arr = np.maximum(p90_arr * e0_arr, 1.0)
                p10_arr = np.minimum(p10_arr, p50_arr)
                p90_arr = np.maximum(p90_arr, p50_arr)

            return (
                [round(float(v), 2) for v in p10_arr],
                [round(float(v), 2) for v in p50_arr],
                [round(float(v), 2) for v in p90_arr],
                "ml",
                [],
            )

        # Physics fallback
        warnings = [self._load_error or "ML model unavailable; using physics model fallback."]
        p10s, p50s, p90s = [], [], []
        for ev in evs:
            p50 = self._nominal_e0(
                ev, distance_km, gain_m, loss_m, avg_speed_kmh,
                temperature_c, num_passengers, ac_on, driving_style,
                headwind_mps=headwind_mps, luggage_kg=luggage_kg, segments=segments,
            )
            p10s.append(round(p50 * 0.85, 2))
            p50s.append(round(p50, 2))
            p90s.append(round(p50 * 1.15, 2))
        return p10s, p50s, p90s, "physics_fallback", warnings

    def predict(
        self,
        ev: EVSpecs,
        distance_km: float,
        mean_gradient_mpkm: float,
        elevation_gain_per_km: float,
        elevation_loss_per_km: float,
        avg_speed_kmh: float,
        highway_fraction: float,
        temperature_c: float,
        num_passengers: int,
        ac_on: bool,
        driving_style: str = "normal",
        elevation_gain_m: float = 0.0,
        elevation_loss_m: float = 0.0,
        apply_conformal: Optional[bool] = None,
        urban_fraction: Optional[float] = None,
        mixed_fraction: Optional[float] = None,
        speed_std_kmh: float = 0.0,
        headwind_mps: float = 0.0,
        luggage_kg: float = 0.0,
        segments: Optional[list[SegmentData]] = None,
    ) -> QuantilePrediction:
        """
        Predict p10/p50/p90 Wh/km.  Falls back to physics model if ML is unavailable.
        """
        p10s, p50s, p90s, source, warnings = self.predict_batch(
            evs=[ev],
            distance_km=distance_km,
            mean_gradient_mpkm=mean_gradient_mpkm,
            elevation_gain_per_km=elevation_gain_per_km,
            elevation_loss_per_km=elevation_loss_per_km,
            avg_speed_kmh=avg_speed_kmh,
            highway_fraction=highway_fraction,
            temperature_c=temperature_c,
            num_passengers=num_passengers,
            ac_on=ac_on,
            driving_style=driving_style,
            elevation_gain_m=elevation_gain_m,
            elevation_loss_m=elevation_loss_m,
            apply_conformal=apply_conformal,
            urban_fraction=urban_fraction,
            mixed_fraction=mixed_fraction,
            speed_std_kmh=speed_std_kmh,
            headwind_mps=headwind_mps,
            luggage_kg=luggage_kg,
            segments=segments,
        )
        return QuantilePrediction(
            p10_wh_per_km=p10s[0],
            p50_wh_per_km=p50s[0],
            p90_wh_per_km=p90s[0],
            source=source,
            warnings=warnings,
        )
