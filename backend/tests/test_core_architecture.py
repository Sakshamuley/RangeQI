"""
Phase 7.5 architecture tests:
  - Pure physics, EV catalogue, validation, and ML modules live under `app.core`
  - Zero web (fastapi, starlette, httpx) or database (sqlalchemy, alembic) imports in `app.core`
  - `app.core.validation` is split into data, calibration, metrics, and reporting
"""
from __future__ import annotations

import ast
from pathlib import Path

CORE_DIR = Path(__file__).resolve().parent.parent / "app" / "core"

FORBIDDEN_ROOTS = {
    "fastapi",
    "starlette",
    "sqlalchemy",
    "alembic",
    "httpx",
}

FORBIDDEN_APP_PREFIXES = (
    "app.api",
    "app.database",
    "app.models",
    "app.services",
    "app.seed",
    "app.main",
    "app.cli",
)


def _collect_imports(py_file: Path) -> set[str]:
    tree = ast.parse(py_file.read_text(encoding="utf-8"), filename=str(py_file))
    found: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                found.add(alias.name)
        elif isinstance(node, ast.ImportFrom) and node.module:
            found.add(node.module)
    return found


def test_core_package_has_no_web_or_database_imports():
    py_files = sorted(CORE_DIR.rglob("*.py"))
    assert len(py_files) >= 10, "Expected physics, ML, and validation modules in app/core/"

    violations: list[str] = []
    for fpath in py_files:
        for mod in _collect_imports(fpath):
            root = mod.split(".", 1)[0]
            if root in FORBIDDEN_ROOTS or mod.startswith(FORBIDDEN_APP_PREFIXES):
                violations.append(f"{fpath.relative_to(CORE_DIR)} imports {mod}")

    assert not violations, "Forbidden web/DB import(s) found in app/core:\n" + "\n".join(violations)


def test_validation_split_submodules_exist_and_export_cleanly():
    from app.core.validation import calibration, data, metrics, reporting

    assert hasattr(calibration, "_calibrate")
    assert hasattr(data, "load_calibrated_config")
    assert hasattr(metrics, "_loo_validation")
    assert hasattr(reporting, "run_validation")
