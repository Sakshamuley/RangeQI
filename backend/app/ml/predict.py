"""Compatibility re-export shim for app.core.ml.predict."""
from __future__ import annotations

from app.core.ml.predict import _CALIBRATED_CONFIG, QuantilePrediction, QuantilePredictor

__all__ = ["QuantilePrediction", "QuantilePredictor", "_CALIBRATED_CONFIG"]
