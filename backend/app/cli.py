"""
RangeIQ offline pipeline CLI.

Run from backend/:
    python -m app.cli seed
    python -m app.cli generate-data
    python -m app.cli train
    python -m app.cli validate
    python -m app.cli all
"""

from __future__ import annotations

import argparse
import logging
import sys
from pathlib import Path
from typing import Optional

from app.database import SessionLocal, init_db
from app.seed import seed_ev_models

logger = logging.getLogger("rangeiq.cli")


def cmd_seed() -> dict[str, int]:
    """Initialise DB tables and upsert EV models from ev_models_seed.csv."""
    init_db()
    db = SessionLocal()
    try:
        counts = seed_ev_models(db)
    finally:
        db.close()
    print(
        f"Seed upsert complete: inserted={counts['inserted']}, updated={counts['updated']}, "
        f"unchanged={counts['unchanged']}, rejected={counts['rejected']}"
    )
    return counts


def cmd_generate_data(
    n_trips: Optional[int] = None,
    n_mc: Optional[int] = None,
    seed: Optional[int] = None,
    output_path: Optional[Path] = None,
) -> Path:
    """Generate Monte Carlo synthetic training dataset."""
    from app.ml.data_gen import (
        N_MC_SAMPLES,
        N_TRIPS_PER_EV,
        OUTPUT_PATH,
        RANDOM_SEED,
        generate,
    )

    out = output_path or OUTPUT_PATH
    df = generate(
        n_trips=n_trips or N_TRIPS_PER_EV,
        n_mc=n_mc or N_MC_SAMPLES,
        seed=RANDOM_SEED if seed is None else seed,
        output_path=out,
    )
    print(f"Generated {len(df)} training rows -> {out}")
    return out


def cmd_train(target: Optional[str] = None, data_path: Optional[Path] = None) -> dict:
    """Train quantile ML models, write conformal thresholds + model metadata."""
    from app.ml.train import train

    res = train(data_path=data_path, target=target)
    meta = res.get("model_metadata") or {}
    print(
        f"Trained models (target={res.get('ml_target')}, version={meta.get('version')}, "
        f"rows={res.get('training_rows')})"
    )
    return res


def cmd_validate() -> dict:
    """Run calibration, LOO, bootstrap CIs, and MC/ML band coverage."""
    from app.validation import run_validation

    res = run_validation()
    loo = res.get("loo_validation", {})
    print(
        f"Validation complete: LOO n={loo.get('n')}, MAE={loo.get('mae_wh_per_km')} Wh/km, "
        f"MAPE={loo.get('mape_pct')}%"
    )
    return res


def cmd_all() -> dict:
    """Run full offline pipeline: seed -> validate -> generate-data -> train."""
    counts = cmd_seed()
    val = cmd_validate()
    out_csv = cmd_generate_data()
    train_res = cmd_train()
    return {
        "seed": counts,
        "validate": val,
        "training_csv": str(out_csv),
        "train": train_res,
    }


def main(argv: list[str] | None = None) -> int:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    parser = argparse.ArgumentParser(
        prog="python -m app.cli",
        description="RangeIQ offline data, validation, and ML pipeline CLI.",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    sub.add_parser("seed", help="Upsert ev_models table from ev_models_seed.csv")

    p_gen = sub.add_parser("generate-data", help="Generate Monte Carlo training_data.csv")
    p_gen.add_argument("--n-trips", type=int, default=None)
    p_gen.add_argument("--n-mc", type=int, default=None)
    p_gen.add_argument("--seed", type=int, default=None)

    p_train = sub.add_parser("train", help="Train quantile ML models and save artifact metadata")
    p_train.add_argument("--target", choices=["energy", "ratio"], default=None)

    sub.add_parser("validate", help="Run calibration, LOO, bootstrap CIs, and band coverage")
    sub.add_parser("all", help="Run seed -> validate -> generate-data -> train in order")

    args = parser.parse_args(argv)
    if args.command == "seed":
        cmd_seed()
    elif args.command == "generate-data":
        cmd_generate_data(n_trips=args.n_trips, n_mc=args.n_mc, seed=args.seed)
    elif args.command == "train":
        cmd_train(target=args.target)
    elif args.command == "validate":
        cmd_validate()
    elif args.command == "all":
        cmd_all()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
