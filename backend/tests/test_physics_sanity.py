"""
Phase 7.2: Physics sanity tests & fixed-input regression suite.

Verifies physical invariants and exact numerical regression outputs:
  - Heavier car uses more energy (Wh/km)
  - Higher speed uses more energy
  - Steeper uphill uses more energy
  - Range falls as HVAC thermal load rises
  - Fixed-input regression produces deterministic component breakdown & range
"""
from __future__ import annotations

import pytest
from app.core.ev_catalog import load_ev_specs
from app.core.physics_config import PhysicsConfig
from app.core.simulator import EVSpecs, SegmentData, range_km, simulate_energy, simulate_energy_simple

BASE_CFG = PhysicsConfig(p_aux_kw=0.1, eta_regen=0.127658)


def _nexon_45() -> EVSpecs:
    return EVSpecs(**load_ev_specs()["Tata Nexon EV 45 kWh"])


class TestPhysicsSanityInvariants:
    def test_heavier_car_uses_more_energy(self):
        base = _nexon_45()
        light = EVSpecs(**{**base.__dict__, "kerb_weight_kg": 1200.0})
        heavy = EVSpecs(**{**base.__dict__, "kerb_weight_kg": 2000.0})

        e_light = simulate_energy_simple(light, 50.0, 100.0, 100.0, 65.0, 28.0, config=BASE_CFG)
        e_heavy = simulate_energy_simple(heavy, 50.0, 100.0, 100.0, 65.0, 28.0, config=BASE_CFG)

        assert e_heavy.total_wh_per_km > e_light.total_wh_per_km
        assert e_heavy.rolling_wh_per_km > e_light.rolling_wh_per_km

    def test_higher_speed_uses_more_energy_on_highway(self):
        ev = _nexon_45()
        e_80 = simulate_energy_simple(ev, 50.0, 0.0, 0.0, 80.0, 28.0, config=BASE_CFG)
        e_110 = simulate_energy_simple(ev, 50.0, 0.0, 0.0, 110.0, 28.0, config=BASE_CFG)

        assert e_110.total_wh_per_km > e_80.total_wh_per_km
        assert e_110.aero_wh_per_km > e_80.aero_wh_per_km

    def test_steeper_uphill_uses_more_energy(self):
        ev = _nexon_45()
        flat = simulate_energy(ev, [SegmentData(0.0, 10_000.0)], 60.0, 28.0, config=BASE_CFG)
        gentle = simulate_energy(ev, [SegmentData(0.02, 10_000.0)], 60.0, 28.0, config=BASE_CFG)
        steep = simulate_energy(ev, [SegmentData(0.06, 10_000.0)], 60.0, 28.0, config=BASE_CFG)

        assert steep.total_wh_per_km > gentle.total_wh_per_km > flat.total_wh_per_km
        assert steep.gradient_wh_per_km > gentle.gradient_wh_per_km > flat.gradient_wh_per_km

    def test_range_falls_as_hvac_load_rises(self):
        ev = _nexon_45()
        no_ac = simulate_energy_simple(ev, 50.0, 0.0, 0.0, 60.0, 22.0, ac_on=False, config=BASE_CFG)
        comfort = simulate_energy_simple(ev, 50.0, 0.0, 0.0, 60.0, 22.0, ac_on=True, config=BASE_CFG)
        hot = simulate_energy_simple(ev, 50.0, 0.0, 0.0, 60.0, 42.0, ac_on=True, config=BASE_CFG)
        cold = simulate_energy_simple(ev, 50.0, 0.0, 0.0, 60.0, 2.0, ac_on=True, config=BASE_CFG)

        r_no_ac = range_km(ev, no_ac.total_wh_per_km)
        r_comfort = range_km(ev, comfort.total_wh_per_km)
        r_hot = range_km(ev, hot.total_wh_per_km)
        r_cold = range_km(ev, cold.total_wh_per_km)

        assert r_no_ac > r_comfort > r_hot
        assert r_comfort > r_cold


class TestFixedInputRegression:
    def test_nexon_45_mixed_route_regression_outputs(self):
        """Pin exact component outputs for a fixed multi-segment route + wind/luggage inputs."""
        ev = _nexon_45()
        segs = [
            SegmentData(0.02, 20_000.0, 60.0),
            SegmentData(-0.01, 20_000.0, 80.0),
            SegmentData(0.00, 20_000.0, 95.0),
        ]
        res = simulate_energy(
            ev=ev,
            segments=segs,
            avg_speed_kmh=75.0,
            temperature_c=35.0,
            driving_style="normal",
            num_passengers=2,
            ac_on=True,
            luggage_kg=20.0,
            config=BASE_CFG,
        )
        assert res.trip_distance_km == pytest.approx(60.0, abs=1e-4)
        assert res.aero_wh_per_km == pytest.approx(63.635, abs=1e-3)
        assert res.rolling_wh_per_km == pytest.approx(51.475, abs=1e-3)
        assert res.gradient_wh_per_km == pytest.approx(15.594, abs=1e-3)
        assert res.inertia_wh_per_km == pytest.approx(30.633, abs=1e-3)
        assert res.regen_wh_per_km == pytest.approx(-4.124, abs=1e-3)
        assert res.auxiliary_wh_per_km == pytest.approx(1.323, abs=1e-3)
        assert res.hvac_wh_per_km == pytest.approx(9.129, abs=1e-3)
        assert res.total_wh_per_km == pytest.approx(167.664, abs=1e-3)
        assert res.total_trip_wh == pytest.approx(10059.846, abs=1e-2)
        assert range_km(ev, res.total_wh_per_km) == pytest.approx(254.974, abs=1e-2)
