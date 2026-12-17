"""
Validate and add a new EV model row to backend/data/ev_models_seed.csv and upsert into SQLite.

Usage examples (run from backend/):
    python scripts/add_ev.py --json '{"model_name": "...", "body_type": "suv", ...}'
    python scripts/add_ev.py --json new_ev.json
    python scripts/add_ev.py --csv-line "New EV,,hatchback,5,12.5,2026-11,https://...,false,350,MIDC,https://...,35,33.25,false,1350,0.31,false,2.25,false,90,true,true,false"
    python scripts/add_ev.py --model-name "New EV" --body-type hatchback --seats 5 ...
"""

from __future__ import annotations

import argparse
import csv
import json
import sys
from pathlib import Path
from typing import Any

# Allow running from either backend/ or backend/scripts/
_BACKEND_ROOT = Path(__file__).resolve().parent.parent
if str(_BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(_BACKEND_ROOT))

from app.core.validation import VALIDATION_CSV
from app.database import SessionLocal, init_db
from app.seed import SEED_CSV, seed_ev_models, validate_row
from sqlalchemy.orm import Session


def _read_csv_header_and_names(csv_path: Path) -> tuple[list[str], set[str]]:
    if not csv_path.exists():
        raise FileNotFoundError(f"Seed CSV not found: {csv_path}")
    with open(csv_path, newline="", encoding="utf-8") as fh:
        reader = csv.DictReader(fh)
        header = list(reader.fieldnames or [])
        names = {(r.get("model_name") or "").strip() for r in reader}
    return header, names


def _row_to_csv_dict(cleaned_or_raw: dict[str, Any], raw_row: dict[str, str], header: list[str]) -> dict[str, str]:
    """Serialise validated fields back into CSV column order matching header."""
    def _bool_str(val: bool) -> str:
        return "true" if val else "false"

    mapping: dict[str, str] = {}
    for col in header:
        if col in cleaned_or_raw and isinstance(cleaned_or_raw[col], bool):
            mapping[col] = _bool_str(cleaned_or_raw[col])
        elif col in cleaned_or_raw and cleaned_or_raw[col] is not None:
            mapping[col] = str(cleaned_or_raw[col])
        else:
            mapping[col] = (raw_row.get(col) or "").strip()
    return mapping


def _has_road_test_case(model_name: str, val_csv: Path = VALIDATION_CSV) -> bool:
    if not val_csv.exists():
        return False
    with open(val_csv, newline="", encoding="utf-8") as fh:
        return any((r.get("ev_name") or "").strip() == model_name for r in csv.DictReader(fh))


def format_next_steps(cleaned: dict[str, Any], val_csv: Path = VALIDATION_CSV) -> list[str]:
    """Return human-readable follow-up actions required after adding an EV."""
    name = cleaned["model_name"]
    steps: list[str] = [
        "Regenerate synthetic training data: python scripts/generate_training_data.py",
        "Retrain ML quantile models & conformal thresholds: python -m app.ml.train",
    ]
    if not _has_road_test_case(name, val_csv=val_csv):
        steps.append(
            f"Add a sourced road-test row (with independent_source_url) for '{name}' "
            f"to {val_csv.name} and re-run: python -m app.validation"
        )
    else:
        steps.append("Re-run road-test validation: python -m app.validation")

    missing_or_assumed = []
    if cleaned.get("ex_showroom_price_lakh") is None:
        missing_or_assumed.append("ex_showroom_price_lakh / price_date / price_source_url")
    if cleaned.get("drag_coefficient_assumed"):
        missing_or_assumed.append("drag_coefficient")
    if cleaned.get("frontal_area_assumed"):
        missing_or_assumed.append("frontal_area_m2")
    if cleaned.get("usable_battery_assumed"):
        missing_or_assumed.append("usable_battery_kwh")
    if missing_or_assumed:
        steps.append(
            "Fill remaining unknown/assumed fields with source URLs in ev_models_seed.csv "
            f"and docs/DATA_TODO.md: {', '.join(missing_or_assumed)}"
        )
    return steps


def add_ev_row(
    raw_row: dict[str, str],
    csv_path: Path | None = None,
    db: Session | None = None,
    upsert_db: bool = True,
    val_csv: Path = VALIDATION_CSV,
) -> dict[str, Any]:
    """
    Validate a candidate EV row dict, reject invalid/duplicate rows, append to CSV,
    and upsert into the database. Returns summary dict including next_steps.
    """
    target_csv = csv_path or SEED_CSV
    str_row = {k: ("" if v is None else str(v)) for k, v in raw_row.items()}

    cleaned = validate_row(str_row, line_number=0)
    if cleaned is None:
        raise ValueError(
            f"Validation failed for EV row '{str_row.get('model_name', '?')}'. "
            "Check required physics specs and bounds."
        )

    header, existing_names = _read_csv_header_and_names(target_csv)
    model_name = cleaned["model_name"]
    if model_name in existing_names:
        raise ValueError(f"Duplicate model_name '{model_name}' already exists in {target_csv}")

    csv_dict = _row_to_csv_dict(cleaned, str_row, header)
    # Ensure trailing newline before appending
    existing_text = target_csv.read_text(encoding="utf-8")
    needs_leading_newline = len(existing_text) > 0 and not existing_text.endswith("\n")

    with open(target_csv, "a", newline="", encoding="utf-8") as fh:
        if needs_leading_newline:
            fh.write("\n")
        writer = csv.DictWriter(fh, fieldnames=header, lineterminator="\n")
        writer.writerow(csv_dict)

    counts = {"inserted": 0, "updated": 0, "unchanged": 0, "rejected": 0}
    if upsert_db:
        if db is not None:
            counts = seed_ev_models(db, csv_path=target_csv)
        else:
            init_db()
            session = SessionLocal()
            try:
                counts = seed_ev_models(session, csv_path=target_csv)
            finally:
                session.close()

    next_steps = format_next_steps(cleaned, val_csv=val_csv)
    return {
        "model_name": model_name,
        "csv_path": str(target_csv),
        "upsert": counts,
        "next_steps": next_steps,
    }


def _parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    p = argparse.ArgumentParser(description="Validate, append, and upsert one EV into ev_models_seed.csv.")
    p.add_argument("--json", help="JSON string or path to a .json file describing one EV row")
    p.add_argument("--csv-line", help="Single comma-separated CSV row matching ev_models_seed.csv columns")
    p.add_argument("--csv-path", type=Path, default=None, help="Override seed CSV path")
    p.add_argument("--no-db", action="store_true", help="Validate and append CSV only without DB upsert")

    # Individual field options matching CSV columns
    p.add_argument("--model-name")
    p.add_argument("--variant", default="")
    p.add_argument("--body-type")
    p.add_argument("--seats")
    p.add_argument("--ex-showroom-price-lakh", default="")
    p.add_argument("--price-date", default="")
    p.add_argument("--price-source-url", default="")
    p.add_argument("--price-assumed", default="")
    p.add_argument("--claimed-range-km")
    p.add_argument("--claimed-cycle")
    p.add_argument("--spec-source-url", default="")
    p.add_argument("--battery-capacity-kwh")
    p.add_argument("--usable-battery-kwh", default="")
    p.add_argument("--usable-battery-assumed", default="true")
    p.add_argument("--kerb-weight-kg")
    p.add_argument("--drag-coefficient")
    p.add_argument("--drag-coefficient-assumed", default="true")
    p.add_argument("--frontal-area-m2")
    p.add_argument("--frontal-area-assumed", default="true")
    p.add_argument("--motor-power-kw")
    p.add_argument("--drivetrain-eff-assumed", default="true")
    p.add_argument("--regen-eff-assumed", default="true")
    p.add_argument("--verified", default="false")
    return p.parse_args(argv)


def _row_from_args(args: argparse.Namespace, csv_path: Path) -> dict[str, str]:
    if args.json:
        candidate = Path(args.json)
        raw_text = candidate.read_text(encoding="utf-8") if candidate.exists() else args.json
        data = json.loads(raw_text)
        if not isinstance(data, dict):
            raise ValueError("--json must decode to a JSON object")
        return {k: ("" if v is None else str(v)) for k, v in data.items()}

    if args.csv_line:
        header, _ = _read_csv_header_and_names(csv_path)
        values = next(csv.reader([args.csv_line]))
        if len(values) != len(header):
            raise ValueError(
                f"CSV line has {len(values)} columns, expected {len(header)}: {header}"
            )
        return dict(zip(header, values))

    if args.model_name:
        return {
            "model_name": args.model_name,
            "variant": args.variant,
            "body_type": args.body_type or "",
            "seats": args.seats or "",
            "ex_showroom_price_lakh": args.ex_showroom_price_lakh,
            "price_date": args.price_date,
            "price_source_url": args.price_source_url,
            "price_assumed": args.price_assumed,
            "claimed_range_km": args.claimed_range_km or "",
            "claimed_cycle": args.claimed_cycle or "",
            "spec_source_url": args.spec_source_url,
            "battery_capacity_kwh": args.battery_capacity_kwh or "",
            "usable_battery_kwh": args.usable_battery_kwh,
            "usable_battery_assumed": args.usable_battery_assumed,
            "kerb_weight_kg": args.kerb_weight_kg or "",
            "drag_coefficient": args.drag_coefficient or "",
            "drag_coefficient_assumed": args.drag_coefficient_assumed,
            "frontal_area_m2": args.frontal_area_m2 or "",
            "frontal_area_assumed": args.frontal_area_assumed,
            "motor_power_kw": args.motor_power_kw or "",
            "drivetrain_eff_assumed": args.drivetrain_eff_assumed,
            "regen_eff_assumed": args.regen_eff_assumed,
            "verified": args.verified,
        }

    raise ValueError("Provide --json, --csv-line, or --model-name with EV specs.")


def main(argv: list[str] | None = None) -> int:
    args = _parse_args(argv)
    target_csv = args.csv_path or SEED_CSV
    try:
        raw_row = _row_from_args(args, target_csv)
        summary = add_ev_row(raw_row, csv_path=target_csv, upsert_db=not args.no_db)
    except Exception as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1

    print(f"Added '{summary['model_name']}' to {summary['csv_path']}")
    if not args.no_db:
        u = summary["upsert"]
        print(
            f"DB upsert: inserted={u['inserted']}, updated={u['updated']}, "
            f"unchanged={u['unchanged']}, rejected={u['rejected']}"
        )
    print("\nNext steps required:")
    for i, step in enumerate(summary["next_steps"], start=1):
        print(f"  {i}. {step}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
