"""
Phase 2: Report which EVs in validation_cases.csv still lack a second (independent) source.

Usage:
    cd backend
    python scripts/check_sources.py
"""
from __future__ import annotations

import sys
from pathlib import Path

# Allow running from either backend/ or backend/scripts/
_REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(_REPO_ROOT))

from app.core.validation import VALIDATION_CSV, check_missing_independent_sources


def main() -> None:
    missing = check_missing_independent_sources()
    if not missing:
        print("All EVs in validation_cases.csv have an independent_source_url. Good.")
        return

    print(f"{len(missing)} EV(s) still lack a second independent source URL:")
    for name in missing:
        print(f"  - {name}")
    print()
    print(f"Edit {VALIDATION_CSV} and fill in the 'independent_source_url' column.")


if __name__ == "__main__":
    main()
