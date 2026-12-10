"""Model artifact provenance metadata and staleness checks (Phase 3)."""

from __future__ import annotations

import hashlib
import json
import subprocess
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional

from app.seed import load_ev_specs

METADATA_FILENAME = "model_metadata.json"
CALIBRATED_PARAMS_PATH = Path(__file__).resolve().parent.parent.parent / "data" / "calibrated_params.json"
REPO_ROOT = Path(__file__).resolve().parent.parent.parent.parent


def compute_ev_specs_hash(csv_path: Path | None = None) -> str:
    """Return SHA-256 hex digest of canonical EV physics specs from ev_models_seed.csv."""
    specs = load_ev_specs(csv_path)
    canonical = json.dumps(specs, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def compute_calibrated_params_hash(calib_path: Path | None = None) -> str:
    """Return SHA-256 hex digest of calibrated parameter values + bootstrap spreads."""
    path = calib_path or CALIBRATED_PARAMS_PATH
    if not path.exists():
        return "missing"
    try:
        with open(path, encoding="utf-8") as fh:
            data = json.load(fh)
        payload = {
            "p_aux_kw": data.get("p_aux_kw"),
            "eta_regen": data.get("eta_regen"),
            "bootstrap_p_aux_std": data.get("bootstrap_p_aux_std"),
            "bootstrap_eta_regen_std": data.get("bootstrap_eta_regen_std"),
        }
        canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"))
        return hashlib.sha256(canonical.encode("utf-8")).hexdigest()
    except Exception:
        return "unreadable"


def get_git_commit() -> Optional[str]:
    """Return current git short SHA if inside a git worktree, else None."""
    try:
        res = subprocess.run(
            ["git", "rev-parse", "--short", "HEAD"],
            cwd=str(REPO_ROOT),
            capture_output=True,
            text=True,
            timeout=2,
        )
        if res.returncode == 0:
            sha = res.stdout.strip()
            return sha or None
    except Exception:
        pass
    return None


def build_model_metadata(ml_target: str, training_row_count: int) -> dict[str, Any]:
    """Build provenance metadata saved alongside trained model artifacts."""
    now = datetime.now(timezone.utc)
    ev_hash = compute_ev_specs_hash()
    calib_hash = compute_calibrated_params_hash()
    commit = get_git_commit()
    version = f"{ml_target}-{now.strftime('%Y%m%dT%H%M%SZ')}-{ev_hash[:8]}"
    return {
        "version": version,
        "created_at": now.isoformat(),
        "git_commit": commit,
        "ev_specs_hash": ev_hash,
        "calibrated_params_hash": calib_hash,
        "training_row_count": int(training_row_count),
        "ml_target": ml_target,
    }


def load_model_metadata(models_dir: Path) -> Optional[dict[str, Any]]:
    """Load model_metadata.json from models_dir, or None if missing/invalid."""
    meta_path = models_dir / METADATA_FILENAME
    if not meta_path.exists():
        return None
    try:
        with open(meta_path, encoding="utf-8") as fh:
            data = json.load(fh)
        return data if isinstance(data, dict) else None
    except Exception:
        return None


def check_artifact_staleness(
    meta: Optional[dict[str, Any]],
    csv_path: Path | None = None,
    calib_path: Path | None = None,
) -> tuple[bool, list[str]]:
    """
    Compare saved model metadata hashes against current EV_SPECS and calibrated_params.
    Returns (is_stale, reasons).
    """
    if meta is None:
        return True, ["Model metadata missing (model_metadata.json not found)"]

    reasons: list[str] = []
    current_ev_hash = compute_ev_specs_hash(csv_path)
    saved_ev_hash = meta.get("ev_specs_hash")
    if saved_ev_hash != current_ev_hash:
        reasons.append(
            "EV catalogue has changed since model training "
            f"(ev_specs_hash {str(saved_ev_hash)[:8]} != {current_ev_hash[:8]})"
        )

    current_calib_hash = compute_calibrated_params_hash(calib_path)
    saved_calib_hash = meta.get("calibrated_params_hash")
    if saved_calib_hash != current_calib_hash:
        reasons.append(
            "Calibrated physics parameters have changed since model training "
            f"(calibrated_params_hash {str(saved_calib_hash)[:8]} != {current_calib_hash[:8]})"
        )

    return bool(reasons), reasons
