"""RangeIQ FastAPI application entry point."""

from __future__ import annotations

import logging
import os
import sys
import time
import uuid
from contextlib import asynccontextmanager
from pathlib import Path

# Load .env before any other import so env vars are available immediately.
# The file is optional — the app works without it.
try:
    from dotenv import load_dotenv
    load_dotenv(Path(__file__).resolve().parent.parent / ".env", verbose=False)
except ImportError:
    pass  # python-dotenv not installed in CI minimal env

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware

# Ensure backend root is on sys.path when running as module or script
BACKEND_ROOT = Path(__file__).resolve().parent.parent
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

from app.api.routes import router
from app.database import SessionLocal, init_db
from app.logging_config import configure_logging
from app.seed import seed_ev_models

configure_logging()
logger = logging.getLogger("rangeiq")


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Initialise DB, upsert EV catalogue, and load pre-trained ML artifacts (no training/validation)."""
    init_db()
    db = SessionLocal()
    try:
        seed_ev_models(db)
        try:
            from app.services.retention import purge_expired_scans

            purge_expired_scans(db)
        except Exception as exc:
            logger.warning("Expired scan purge failed (%s)", exc)
    finally:
        db.close()

    # Load ML artifacts only (never run offline training or full validation at startup)
    try:
        from app.services.recommend_service import _get_predictor

        predictor = _get_predictor()
        if predictor.is_ready:
            logger.info(
                "ML quantile models loaded successfully (version=%s, target=%s)",
                predictor.version,
                predictor.ml_target,
            )
        elif predictor.is_loaded and predictor.is_stale:
            logger.warning(
                "ML artifacts are STALE (%s); serving documented ±15%% physics fallback. "
                "Run 'python -m app.cli generate-data && python -m app.cli train' to refresh.",
                "; ".join(predictor.stale_reasons),
            )
        else:
            logger.warning(
                "ML artifacts missing or unavailable (%s); serving documented ±15%% physics fallback. "
                "Run 'python -m app.cli train' to build models.",
                predictor._load_error,
            )
    except Exception as exc:
        logger.warning("ML model load failed (%s); physics fallback active.", exc)

    logger.info("RangeIQ backend ready")
    yield


# CORS: restrict to the frontend origin.  Use FRONTEND_ORIGIN env var to
# override (e.g. in production).  Wildcard + credentials is forbidden by
# the CORS spec and was removed here.
_frontend_origin = os.getenv("FRONTEND_ORIGIN", "http://localhost:5173")
_allowed_origins = [o.strip() for o in _frontend_origin.split(",") if o.strip()]

app = FastAPI(
    title="RangeIQ API",
    description="AI-Powered EV Range & Suitability Simulator",
    version="2.0.0",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=_allowed_origins,
    allow_credentials=False,   # never combine wildcard-like origins with credentials
    allow_methods=["GET", "POST"],
    allow_headers=["Content-Type", "Accept", "X-Session-Id"],
    expose_headers=["X-Session-Id", "X-Request-Id", "X-Price-Filter-Excluded-Null"],
)


@app.middleware("http")
async def structured_request_logging(request: Request, call_next):
    request_id = request.headers.get("X-Request-Id") or str(uuid.uuid4())[:8]
    t0 = time.perf_counter()
    response = await call_next(request)
    duration_ms = round((time.perf_counter() - t0) * 1000.0, 2)
    response.headers["X-Request-Id"] = request_id
    logger.info(
        "%s %s -> %s (%.2f ms)",
        request.method,
        request.url.path,
        response.status_code,
        duration_ms,
        extra={
            "request_id": request_id,
            "method": request.method,
            "path": request.url.path,
            "status_code": response.status_code,
            "duration_ms": duration_ms,
        },
    )
    return response


app.include_router(router, prefix="/api/v1")
app.include_router(router, prefix="/api")   # backward-compatible alias until frontend migrates


@app.get("/")
def root():
    return {"service": "RangeIQ", "version": "2.0.0", "docs": "/docs", "status": "ok"}
