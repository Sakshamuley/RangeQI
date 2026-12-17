"""
Phase 2: Tests for honest validation additions.
"""
from __future__ import annotations

import json
import math

import pytest

# ---------------------------------------------------------------------------
# Helpers / fixtures
# ---------------------------------------------------------------------------

@pytest.fixture()
def calib_json(tmp_path):
    """Write a minimal calibrated_params.json for tests that need it."""
    cp = {
        "p_aux_kw": 0.1,
        "eta_regen": 0.1277,
        "bootstrap_p_aux_std": 0.377,
        "bootstrap_eta_regen_std": 0.087,
        "bootstrap_p_aux_mean": 0.21,
        "bootstrap_eta_regen_mean": 0.16,
        "bootstrap_p_aux_p5": 0.1,
        "bootstrap_p_aux_p95": 0.95,
        "bootstrap_eta_regen_p5": 0.09,
        "bootstrap_eta_regen_p95": 0.31,
        "bootstrap_n": 10,
        "bootstrap_seed": 42,
    }
    p = tmp_path / "calibrated_params.json"
    p.write_text(json.dumps(cp))
    return p


# ---------------------------------------------------------------------------
# validation_cases.csv has independent_source_url column
# ---------------------------------------------------------------------------

class TestValidationCsvColumns:
    def test_has_independent_source_url_column(self):
        import csv

        from app.core.validation import VALIDATION_CSV
        with open(VALIDATION_CSV, newline="", encoding="utf-8") as f:
            reader = csv.DictReader(f)
            assert "independent_source_url" in reader.fieldnames, (
                "validation_cases.csv must have 'independent_source_url' column"
            )

    def test_autocar_rows_have_empty_independent_source_url(self):
        """All 16 Autocar rows should have an empty independent_source_url (not filled in)."""
        import csv

        from app.core.validation import VALIDATION_CSV
        with open(VALIDATION_CSV, newline="", encoding="utf-8") as f:
            for row in csv.DictReader(f):
                if "Gaadify" in row["ev_name"]:
                    continue
                url = row.get("independent_source_url", "").strip()
                # Empty by default — not filled (spec says "empty by default")
                assert url == "", (
                    f"{row['ev_name']}: independent_source_url should be empty by default"
                )

    def test_exactly_16_autocar_rows(self):
        import csv

        from app.core.validation import VALIDATION_CSV
        with open(VALIDATION_CSV, newline="", encoding="utf-8") as f:
            rows = [r for r in csv.DictReader(f) if "Gaadify" not in r["ev_name"]]
        assert len(rows) == 16, f"Expected 16 Autocar rows, got {len(rows)}"


# ---------------------------------------------------------------------------
# check_missing_independent_sources
# ---------------------------------------------------------------------------

class TestMissingSourcesReporter:
    def test_all_16_missing_by_default(self):
        from app.core.validation import check_missing_independent_sources
        missing = check_missing_independent_sources()
        assert len(missing) == 16, (
            f"Expected 16 EVs with no independent source, got {len(missing)}"
        )

    def test_gaadify_not_in_missing(self):
        from app.core.validation import check_missing_independent_sources
        missing = check_missing_independent_sources()
        assert not any("Gaadify" in name for name in missing)

    def test_custom_csv_with_one_filled(self, tmp_path):
        import csv

        from app.core.validation import VALIDATION_CSV, check_missing_independent_sources
        # Read original
        with open(VALIDATION_CSV, newline="", encoding="utf-8") as f:
            rows = list(csv.DictReader(f))
        fieldnames = list(rows[0].keys())
        # Fill in one source
        rows[0]["independent_source_url"] = "https://example.com/test"
        custom_csv = tmp_path / "vc.csv"
        with open(custom_csv, "w", newline="", encoding="utf-8") as f:
            w = csv.DictWriter(f, fieldnames=fieldnames)
            w.writeheader()
            w.writerows(rows)
        missing = check_missing_independent_sources(custom_csv)
        assert len(missing) == 15


# ---------------------------------------------------------------------------
# Gaadify cross-check labelling
# ---------------------------------------------------------------------------

class TestGaadifyCrossCheckLabel:
    def test_gaadify_note_in_cross_check(self):
        from app.core.validation import _gaadify_cross_check, load_calibrated_config
        try:
            config = load_calibrated_config()
        except FileNotFoundError:
            from app.core.physics_config import PhysicsConfig
            config = PhysicsConfig(p_aux_kw=0.1, eta_regen=0.1277)
        result = _gaadify_cross_check(config)
        note = result.get("note", "")
        assert "CALIBRATION-SET CROSS-CHECK" in note.upper()
        assert "NOT INDEPENDENT" in note.upper()


# ---------------------------------------------------------------------------
# LOO validation
# ---------------------------------------------------------------------------

class TestLOOValidation:
    @pytest.fixture(autouse=True)
    def _patch_bootstrap(self, monkeypatch):
        """Speed up by not running bootstrap inside LOO tests."""
        from app.core.validation import calibration as val_calib
        monkeypatch.setattr(val_calib, "BOOTSTRAP_N", 2)

    def _load_cases(self):
        from app.core.validation import _load_validation_cases
        return _load_validation_cases()

    def test_loo_has_16_entries(self):
        from app.core.validation import _loo_validation
        cases = self._load_cases()
        result = _loo_validation(cases)
        assert result["n"] == 16
        assert len(result["entries"]) == 16

    def test_loo_has_metrics(self):
        from app.core.validation import _loo_validation
        cases = self._load_cases()
        result = _loo_validation(cases)
        assert "mae_wh_per_km" in result
        assert "mape_pct" in result
        assert "spearman_rho" in result
        assert result["mae_wh_per_km"] > 0
        assert result["mape_pct"] > 0

    def test_loo_entries_have_required_fields(self):
        from app.core.validation import _loo_validation
        cases = self._load_cases()
        result = _loo_validation(cases)
        required = {"ev_name", "measured_wh_per_km", "predicted_wh_per_km",
                    "abs_error_wh_per_km", "pct_error", "loo_p_aux_kw", "loo_eta_regen"}
        for entry in result["entries"]:
            assert required <= set(entry.keys()), (
                f"Entry for {entry.get('ev_name')} missing fields"
            )

    def test_loo_no_case_uses_own_data(self):
        """
        Each fold must train on 15 cases only. We can verify indirectly:
        the LOO p_aux_kw and eta_regen should vary across folds.
        """
        from app.core.validation import _loo_validation
        cases = self._load_cases()
        result = _loo_validation(cases)
        p_vals = {e["loo_p_aux_kw"] for e in result["entries"]}
        e_vals = {e["loo_eta_regen"] for e in result["entries"]}
        # Should have more than 1 unique value (varies across held-out cases)
        assert len(p_vals) > 1 or len(e_vals) > 1, (
            "LOO params should vary across folds"
        )

    def test_loo_spearman_finite(self):
        from app.core.validation import _loo_validation
        cases = self._load_cases()
        result = _loo_validation(cases)
        assert math.isfinite(result["spearman_rho"])
        assert -1.0 <= result["spearman_rho"] <= 1.0


# ---------------------------------------------------------------------------
# Bootstrap CI
# ---------------------------------------------------------------------------

class TestBootstrapCI:
    def test_bootstrap_ci_has_required_keys(self):
        from app.core.validation import _bootstrap_ci_metrics, _load_validation_cases, load_calibrated_config
        try:
            config = load_calibrated_config()
        except FileNotFoundError:
            from app.core.physics_config import PhysicsConfig
            config = PhysicsConfig(p_aux_kw=0.1, eta_regen=0.1277)
        cases = _load_validation_cases()
        # Use tiny n for speed
        result = _bootstrap_ci_metrics(cases, config, n=20, seed=42)
        required_top = {"n", "seed", "mae_wh_per_km", "mape_pct", "spearman_rho",
                        "paired_diff_vs_claimed_mae"}
        assert required_top <= set(result.keys())
        # Each metric dict has ci_lower_95, ci_upper_95, mean
        for metric in ("mae_wh_per_km", "mape_pct", "spearman_rho",
                       "paired_diff_vs_claimed_mae"):
            assert "ci_lower_95" in result[metric]
            assert "ci_upper_95" in result[metric]
            assert "mean" in result[metric]

    def test_bootstrap_ci_ordered(self):
        from app.core.validation import _bootstrap_ci_metrics, _load_validation_cases, load_calibrated_config
        try:
            config = load_calibrated_config()
        except FileNotFoundError:
            from app.core.physics_config import PhysicsConfig
            config = PhysicsConfig(p_aux_kw=0.1, eta_regen=0.1277)
        cases = _load_validation_cases()
        result = _bootstrap_ci_metrics(cases, config, n=20, seed=42)
        for metric in ("mae_wh_per_km", "mape_pct"):
            lo = result[metric]["ci_lower_95"]
            hi = result[metric]["ci_upper_95"]
            assert lo <= hi, f"{metric}: CI lower {lo} > upper {hi}"
            assert lo >= 0, f"{metric}: CI lower {lo} < 0"


# ---------------------------------------------------------------------------
# Wilson CI
# ---------------------------------------------------------------------------

class TestWilsonCI:
    def test_all_inside(self):
        from app.core.validation import _wilson_ci
        lo, hi = _wilson_ci(10, 10)
        assert lo > 0.0
        assert hi == pytest.approx(1.0, abs=0.001)

    def test_none_inside(self):
        from app.core.validation import _wilson_ci
        lo, hi = _wilson_ci(0, 10)
        assert lo == pytest.approx(0.0, abs=0.001)
        assert hi < 1.0

    def test_empty(self):
        from app.core.validation import _wilson_ci
        lo, hi = _wilson_ci(0, 0)
        assert lo == 0.0
        assert hi == 1.0

    def test_half(self):
        from app.core.validation import _wilson_ci
        lo, hi = _wilson_ci(5, 10)
        assert lo < 0.5 < hi


# ---------------------------------------------------------------------------
# Band coverage (MC) — fast smoke test
# ---------------------------------------------------------------------------

class TestMCBandCoverage:
    def test_mc_band_has_required_keys(self):
        from app.core.validation import _band_coverage_mc, _load_validation_cases
        cases = _load_validation_cases()[:3]  # just 3 cases for speed
        result = _band_coverage_mc(cases, n_draws=10, seed=42)
        required = {"n", "n_inside_band", "coverage", "wilson_ci_95_lower",
                    "wilson_ci_95_upper", "mean_band_width_wh_per_km", "details"}
        assert required <= set(result.keys())

    def test_mc_band_coverage_is_fraction(self):
        from app.core.validation import _band_coverage_mc, _load_validation_cases
        cases = _load_validation_cases()[:3]
        result = _band_coverage_mc(cases, n_draws=10, seed=42)
        assert 0.0 <= result["coverage"] <= 1.0

    def test_mc_band_details_count(self):
        from app.core.validation import _band_coverage_mc, _load_validation_cases
        cases = _load_validation_cases()[:3]
        result = _band_coverage_mc(cases, n_draws=10, seed=42)
        assert len(result["details"]) == 3
        for d in result["details"]:
            assert "in_band" in d
            assert isinstance(d["in_band"], bool)
            assert d["mc_p10_wh_per_km"] <= d["mc_p90_wh_per_km"]


# ---------------------------------------------------------------------------
# run_validation integration (fast monkeypatched version)
# ---------------------------------------------------------------------------

class TestRunValidationPhase2:
    @pytest.fixture(autouse=True)
    def _patch_for_speed(self, monkeypatch, tmp_path):
        from app.core.validation import calibration as val_calib
        from app.core.validation import data as val_data
        from app.core.validation import metrics as val_metrics
        monkeypatch.setattr(val_calib, "BOOTSTRAP_N", 2)
        monkeypatch.setattr(val_metrics, "LOO_BOOTSTRAP_N", 5)
        monkeypatch.setattr(val_metrics, "MC_BAND_N", 3)
        fake_cp = tmp_path / "cp.json"
        fake_cp.write_text(json.dumps({
            "p_aux_kw": 0.1, "eta_regen": 0.1277,
            "bootstrap_p_aux_std": 0.377, "bootstrap_eta_regen_std": 0.087,
            "bootstrap_p_aux_mean": 0.21, "bootstrap_eta_regen_mean": 0.16,
            "bootstrap_p_aux_p5": 0.1, "bootstrap_p_aux_p95": 0.95,
            "bootstrap_eta_regen_p5": 0.09, "bootstrap_eta_regen_p95": 0.31,
            "bootstrap_n": 2, "bootstrap_seed": 42,
        }))
        monkeypatch.setattr(val_data, "CALIBRATED_PARAMS_JSON", fake_cp)
        fake_vj = tmp_path / "vr.json"
        monkeypatch.setattr(val_data, "VALIDATION_JSON", fake_vj)
        self._vj = fake_vj

    def test_output_has_loo_validation(self):
        from app.core.validation import run_validation
        out = run_validation()
        assert "loo_validation" in out
        assert out["loo_validation"]["n"] == 16

    def test_output_has_bootstrap_ci(self):
        from app.core.validation import run_validation
        out = run_validation()
        assert "bootstrap_ci" in out
        assert out["bootstrap_ci"]["n"] == 5

    def test_output_has_band_coverage(self):
        from app.core.validation import run_validation
        out = run_validation()
        assert "band_coverage" in out
        for key in ("mc_all_cases", "mc_calib_cases", "mc_test_cases", "mc_loo_cases",
                    "ml_all_cases", "ml_calib_cases", "ml_test_cases"):
            assert key in out["band_coverage"], f"Missing band_coverage key: {key}"

    def test_output_has_missing_sources(self):
        from app.core.validation import run_validation
        out = run_validation()
        assert "missing_independent_sources" in out
        assert out["missing_independent_sources"]["n_missing"] == 16

    def test_gaadify_cross_check_labelled(self):
        from app.core.validation import run_validation
        out = run_validation()
        cc = out["cross_check_gaadify"]
        assert cc.get("calibration_set_cross_check") is True
        assert cc.get("independent") is False

    def test_validation_json_written(self):
        from app.core.validation import run_validation
        run_validation()
        assert self._vj.exists()
        with open(self._vj, encoding="utf-8") as f:
            data = json.load(f)
        assert "loo_validation" in data
        assert "band_coverage" in data
