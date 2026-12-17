"""Compatibility re-export shim for app.core.ml.metadata."""
from __future__ import annotations

from app.core.ml.metadata import (
    CALIBRATED_PARAMS_PATH,
    METADATA_FILENAME,
    REPO_ROOT,
    build_model_metadata,
    check_artifact_staleness,
    compute_calibrated_params_hash,
    compute_ev_specs_hash,
    get_git_commit,
    load_model_metadata,
)

__all__ = [
    "CALIBRATED_PARAMS_PATH",
    "METADATA_FILENAME",
    "REPO_ROOT",
    "build_model_metadata",
    "check_artifact_staleness",
    "compute_calibrated_params_hash",
    "compute_ev_specs_hash",
    "get_git_commit",
    "load_model_metadata",
]
