"""Run from the backend folder:  python show_physics.py"""
import csv
import json

from app.core.physics_config import PhysicsConfig
from app.core.simulator import EVSpecs, range_km, simulate_energy_simple

CAR = "Tata Nexon EV 45 kWh"

with open("data/ev_models_seed.csv", encoding="utf-8") as f:
    row = next(r for r in csv.DictReader(f) if r["model_name"] == CAR)
ev = EVSpecs(**{k: float(row[k]) for k in EVSpecs.__dataclass_fields__})

with open("data/calibrated_params.json", encoding="utf-8") as f:
    cal = json.load(f)
config = PhysicsConfig(p_aux_kw=cal["p_aux_kw"], eta_regen=cal["eta_regen"])

result = simulate_energy_simple(
    ev,
    distance_km=150,
    elevation_gain_m=600,
    elevation_loss_m=600,
    avg_speed_kmh=60,
    temperature_c=28,
    num_passengers=2,
    config=config,
)

print(CAR)
for name, value in vars(result).items():
    print(f"{name:24} {value}")
print(f"{'range_km':24} {range_km(ev, result.total_wh_per_km):.1f}")
