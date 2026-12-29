"""FastAPI route handlers — Phase 5: sync handlers + threadpool wrapping."""

from __future__ import annotations

import json
import logging
import uuid
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from fastapi.concurrency import run_in_threadpool
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import BODY_TYPES, EVModel, PredictionScan
from app.schemas import (
    EVModelOut,
    EVPredictionResult,
    PredictRequest,
    PredictResponse,
    RecommendRequest,
    RecommendResponse,
)
from app.services.geocoding_service import geocode
from app.services.rate_limiter import limit_geocode, limit_predict, limit_recommend
from app.services.recommend_service import recommend as _recommend_sync
from app.services.resilience import CircuitBreakerOpenError
from app.services.route_service import get_full_route

SESSION_COOKIE_NAME = "rangeiq_session"
SESSION_HEADER_NAME = "X-Session-Id"

logger = logging.getLogger(__name__)
router = APIRouter()

BACKEND_ROOT    = Path(__file__).resolve().parent.parent.parent
BENCHMARK_JSON  = BACKEND_ROOT / "data" / "benchmark_results.json"
VALIDATION_JSON = BACKEND_ROOT / "data" / "validation_results.json"


def _extract_session_id(request: Request) -> str | None:
    hdr = (request.headers.get(SESSION_HEADER_NAME) or "").strip()
    if hdr:
        return hdr[:64]
    cookie = (request.cookies.get(SESSION_COOKIE_NAME) or "").strip()
    if cookie:
        return cookie[:64]
    return None


def _get_or_create_session_id(request: Request) -> str:
    return _extract_session_id(request) or uuid.uuid4().hex


def _attach_session(response: Response, session_id: str) -> None:
    response.set_cookie(
        key=SESSION_COOKIE_NAME,
        value=session_id,
        httponly=True,
        samesite="lax",
        max_age=30 * 86_400,
    )
    response.headers[SESSION_HEADER_NAME] = session_id


# ── EV model catalogue ────────────────────────────────────────────────────────

@router.get("/ev-models", response_model=list[EVModelOut])
def list_ev_models(
    response: Response,
    body_type: str | None = Query(None),
    price_min: float | None = Query(None, ge=0),
    price_max: float | None = Query(None, ge=0),
    seats_min: int | None = Query(None, ge=1),
    db: Session = Depends(get_db),
):
    """
    List EV models with optional filters.
    NULL-price EVs are excluded from price-range filtering with a warning.
    """
    q = db.query(EVModel)

    if body_type:
        if body_type not in BODY_TYPES:
            raise HTTPException(
                400,
                f"Invalid body_type '{body_type}'. "
                f"Must be one of: {', '.join(BODY_TYPES)}",
            )
        q = q.filter(EVModel.body_type == body_type)

    if seats_min is not None:
        q = q.filter(EVModel.seats >= seats_min)

    evs = q.order_by(EVModel.model_name).all()

    null_price_count = 0
    if price_min is not None or price_max is not None:
        filtered: list[EVModel] = []
        for ev in evs:
            if ev.ex_showroom_price_lakh is None:
                null_price_count += 1
                continue
            if price_min is not None and ev.ex_showroom_price_lakh < price_min:
                continue
            if price_max is not None and ev.ex_showroom_price_lakh > price_max:
                continue
            filtered.append(ev)
        evs = filtered
        if null_price_count:
            response.headers["X-Price-Filter-Excluded-Null"] = str(null_price_count)
            logger.warning(
                "Price filter: %d EV(s) excluded (ex_showroom_price_lakh is NULL)",
                null_price_count,
            )

    return evs


@router.get("/body-types")
def list_body_types():
    """Return all supported EV body-type values."""
    return {"body_types": list(BODY_TYPES)}


# ── Route + elevation + weather ───────────────────────────────────────────────

@router.get("/route-elevation")
async def route_elevation(
    start_lat: float,
    start_lon: float,
    end_lat: float,
    end_lon: float,
    season: str | None = None,
    db: Session = Depends(get_db),
):
    """
    Fetch road geometry (OSRM), elevation (Open-Elevation batched POST)
    and weather (OpenWeatherMap) for a source→destination pair.

    Results are cached in the api_cache table by rounded coordinates.
    Every fallback is returned as a flag + human-readable message.
    """
    result = await get_full_route(
        start_lat, start_lon, end_lat, end_lon,
        season=season,
        db=db,
    )
    result = dict(result)
    result["gradient_segments"] = [
        {"gradient": g, "length_m": l}
        for g, l in result.get("gradient_segments", [])
    ]
    return result


@router.get("/geocode", dependencies=[Depends(limit_geocode)])
async def geocode_place(place: str, db: Session = Depends(get_db)):
    """
    Resolve a place name to lat/lon via Nominatim (OpenStreetMap).
    Results are cached for 7 days.
    """
    try:
        lat, lon = await geocode(place, db=db)
    except ValueError as exc:
        raise HTTPException(404, str(exc)) from exc
    except CircuitBreakerOpenError as exc:
        raise HTTPException(503, str(exc)) from exc
    except Exception as exc:
        raise HTTPException(502, f"Geocoding failed: {exc}") from exc
    return {"place": place, "lat": lat, "lon": lon}


# ── Benchmark / validation data ───────────────────────────────────────────────

@router.get("/benchmark")
def get_benchmark():
    if not BENCHMARK_JSON.exists():
        raise HTTPException(503, "Benchmark not available — run training first")
    with open(BENCHMARK_JSON, encoding="utf-8") as f:
        return json.load(f)


@router.get("/validation")
def get_validation():
    if not VALIDATION_JSON.exists():
        raise HTTPException(503, "Validation not run yet")
    with open(VALIDATION_JSON, encoding="utf-8") as f:
        return json.load(f)


# ── Health ───────────────────────────────────────────────────────────────────

@router.get("/health")
def health_check(db: Session = Depends(get_db)):
    """
    Lightweight non-blocking health check (Phase 3):
      - database_ok & ev_model_count
      - model_loaded, model_ready, model_version, model_stale vs EV catalogue
      - passive last-known status of OSRM, Open-Elevation, and OpenWeatherMap
    """
    from app.core.ml.predict import QuantilePredictor
    from app.services.recommend_service import _get_predictor
    from app.services.service_status import get_all_service_statuses

    database_ok = False
    ev_model_count = 0
    try:
        db.execute(text("SELECT 1"))
        ev_model_count = db.query(EVModel).count()
        database_ok = True
    except Exception as exc:
        logger.warning("Health check DB error: %s", exc)

    predictor = _get_predictor()
    if isinstance(predictor, QuantilePredictor):
        model_loaded = predictor.is_loaded
        model_ready = predictor.is_ready
        model_version = predictor.version
        model_stale = predictor.is_stale
        stale_reasons = predictor.stale_reasons
        model_metadata = predictor.artifact_metadata
    else:
        model_loaded = False
        model_ready = False
        model_version = None
        model_stale = False
        stale_reasons = ["Predictor mocked or uninitialized"]
        model_metadata = None

    overall = "error" if not database_ok else ("ok" if model_ready else "degraded")

    return {
        "status": overall,
        "database_ok": database_ok,
        "ev_model_count": ev_model_count,
        "model_loaded": model_loaded,
        "model_ready": model_ready,
        "model_version": model_version,
        "model_stale": model_stale,
        "stale_reasons": stale_reasons,
        "model_metadata": model_metadata,
        "services": get_all_service_statuses(),
    }


# ── History ───────────────────────────────────────────────────────────────────

def _serialize_scan(s: PredictionScan) -> dict:
    return {
        "id": s.id,
        "created_at": s.created_at.isoformat(),
        "input": json.loads(s.input_json),
        "output": json.loads(s.output_json),
        "model_version": s.model_version,
        "calibrated_params": json.loads(s.calibrated_params_json) if s.calibrated_params_json else None,
    }


@router.get("/history")
def list_history(request: Request, limit: int = 20, db: Session = Depends(get_db)):
    """Return past scans scoped exclusively to the caller's anonymous session id."""
    session_id = _extract_session_id(request)
    if not session_id:
        return []
    scans = (
        db.query(PredictionScan)
        .filter(PredictionScan.session_id == session_id)
        .order_by(PredictionScan.created_at.desc())
        .limit(min(limit, 50))
        .all()
    )
    return [_serialize_scan(s) for s in scans]


@router.get("/scan/{scan_id}")
def get_scan(scan_id: int, request: Request, db: Session = Depends(get_db)):
    """Return a single scan only if it belongs to the caller's anonymous session."""
    session_id = _extract_session_id(request)
    if not session_id:
        raise HTTPException(404, "Scan not found")
    scan = (
        db.query(PredictionScan)
        .filter(
            PredictionScan.id == scan_id,
            PredictionScan.session_id == session_id,
        )
        .first()
    )
    if not scan:
        raise HTTPException(404, "Scan not found")
    return _serialize_scan(scan)


# ── Recommend ─────────────────────────────────────────────────────────────────

@router.post("/recommend", response_model=RecommendResponse, dependencies=[Depends(limit_recommend)])
async def recommend(
    req: RecommendRequest,
    request: Request,
    response: Response,
    db: Session = Depends(get_db),
):
    """
    Ranked EV recommendation for a given route.

    Inputs: route coordinates, optional price range, optional body type,
    and advanced driving-profile parameters.

    Returns a ranked list of EVs with:
      - p10/p50/p90 range bands (conservative / expected / optimistic)
      - verdict: Suitable / Marginal / Not suitable
      - range margin (km and %)
      - trip energy (kWh), estimated charging cost (₹)
      - per-term energy breakdown from the physics model
      - CO₂ comparison vs petrol (illustrative)

    All prices and CO₂ figures are labelled illustrative.
    Fallback warnings are returned when any upstream API is unavailable.
    """
    session_id = _get_or_create_session_id(request)
    _attach_session(response, session_id)

    # Phase 5: await only the external I/O (OSRM/elevation/weather).
    # The blocking DB+ML work is wrapped in run_in_threadpool so it runs
    # in the threadpool rather than on the event loop.
    route_info = await get_full_route(
        req.route.start_lat, req.route.start_lon,
        req.route.end_lat, req.route.end_lon,
        db=db,
    )
    return await run_in_threadpool(_recommend_sync, req, db, route_info, session_id)


# ── Predict (single-model mode) ───────────────────────────────────────────────

def _predict_sync(
    req: PredictRequest,
    db: Session,
    route_info: dict,
    session_id: str | None = None,
) -> PredictResponse:
    """Blocking DB + physics + ML evaluation for POST /api/predict (runs in threadpool)."""
    from app.services.recommend_service import (
        _evaluate_ev,
        _predict_round_trip_evs_vectorised,
        _segments_from_route,
        build_request_data_quality,
        get_scan_provenance_snapshot,
    )

    api_warnings: list[str] = list(route_info.get("fallback_warnings", []))
    distance_km = route_info["distance_km"]
    trip_distance_km = distance_km * (2 if req.round_trip else 1)
    required_km = round(trip_distance_km * (1.0 + req.reserve_pct / 100.0), 1)
    segments = _segments_from_route(
        route_info["gradient_segments"], route_info.get("segment_speeds_kmh")
    )

    evs = db.query(EVModel).filter(EVModel.id.in_(req.ev_model_ids)).all()
    if not evs:
        raise HTTPException(404, "No EV models found for the given IDs")

    requested_count = len(evs)
    evs = [ev for ev in evs if ev.seats >= req.num_passengers]
    seats_excluded = requested_count - len(evs)
    if seats_excluded > 0:
        if evs:
            api_warnings.append(
                f"{seats_excluded} EV(s) excluded because they have fewer than "
                f"{req.num_passengers} seats (including the driver)."
            )
        else:
            api_warnings.append(
                f"No selected EVs have enough seats for {req.num_passengers} people "
                "(including the driver). Try lowering the passenger count."
            )

    class _FakeReq:
        driving_style = req.driving_style
        num_passengers = req.num_passengers
        ac_on = req.ac_on
        round_trip = req.round_trip
        luggage_kg = req.luggage_kg
        wind_speed_mps = req.wind_speed_mps
        wind_direction_deg = req.wind_direction_deg

    fake_req = _FakeReq()
    ml_p10s, ml_p50s, ml_p90s, ml_available, ml_vec_warns = _predict_round_trip_evs_vectorised(
        evs, route_info, fake_req, segments=segments
    )
    if not ml_available:
        for w in ml_vec_warns:
            if w not in api_warnings:
                api_warnings.append(w)

    predictions = []
    ml_warns: list[str] = []
    for i, ev_row in enumerate(evs):
        try:
            r = _evaluate_ev(
                ev_row, segments, route_info, fake_req,
                required_km=required_km,
                trip_distance_km=trip_distance_km,
                warnings_out=ml_warns,
                ml_p10=ml_p10s[i],
                ml_p50=ml_p50s[i],
                ml_p90=ml_p90s[i],
            )
            predictions.append(EVPredictionResult(
                ev_model_id=r.ev_model_id,
                model_name=r.model_name,
                claimed_range_km=r.claimed_range_km,
                predicted_range=r.predicted_range,
                verdict=r.verdict,
                range_margin_km=r.range_margin_km,
                range_margin_pct=r.range_margin_pct,
                p50_margin_km=r.p50_margin_km,
                p50_margin_pct=r.p50_margin_pct,
                trip_energy_kwh=r.trip_energy_kwh,
                energy_breakdown=r.energy_breakdown,
                carbon=r.carbon,
                warnings=r.warnings,
                data_quality=r.data_quality,
            ))
        except Exception as exc:
            api_warnings.append(f"Could not evaluate {ev_row.model_name}: {exc}")

    for w in ml_warns:
        if w not in api_warnings:
            api_warnings.append(w)

    model_version, calib_snapshot = get_scan_provenance_snapshot()
    scan = PredictionScan(
        session_id=session_id,
        input_json=json.dumps(req.model_dump()),
        output_json=json.dumps({"n_evs": len(predictions)}),
        model_version=model_version,
        calibrated_params_json=json.dumps(calib_snapshot),
    )
    db.add(scan)
    db.commit()
    db.refresh(scan)

    req_data_quality = build_request_data_quality(route_info, ml_available=ml_available or not ml_warns)

    return PredictResponse(
        scan_id=scan.id,
        trip_distance_km=round(trip_distance_km, 2),
        temperature_c=round(route_info["temperature_c"], 1),
        elevation_gain_m=round(route_info["elevation_gain_m"], 1),
        elevation_loss_m=round(route_info["elevation_loss_m"], 1),
        required_km=required_km,
        predictions=predictions,
        route_profile=route_info.get("profile", [])[:200],
        api_warnings=api_warnings,
        data_quality=req_data_quality,
    )


@router.post("/predict", response_model=PredictResponse, dependencies=[Depends(limit_predict)])
async def predict(
    req: PredictRequest,
    request: Request,
    response: Response,
    db: Session = Depends(get_db),
):
    """
    Check specific EV model(s) against a route — uses the same pipeline as /recommend.
    Awaits external routing I/O, then executes blocking DB/ML work in threadpool.
    """
    session_id = _get_or_create_session_id(request)
    _attach_session(response, session_id)

    if req.route:
        route_info = await get_full_route(
            req.route.start_lat, req.route.start_lon,
            req.route.end_lat, req.route.end_lon,
            db=db,
        )
    elif req.daily_distance_km:
        from app.services.weather_service import (
            DEFAULT_TEMPERATURE_C,
            SEASON_TEMPS,
            current_india_season,
        )
        season_name = current_india_season()
        season_temp = SEASON_TEMPS.get(season_name, DEFAULT_TEMPERATURE_C)
        route_info = {
            "distance_km": req.daily_distance_km,
            "duration_s": req.daily_distance_km / 60.0 * 3600,
            "avg_speed_kmh": 60.0,
            "elevation_gain_m": 0.0,
            "elevation_loss_m": 0.0,
            "start_elevation_m": 0.0,
            "temperature_c": season_temp,
            "gradient_segments": [(0.0, req.daily_distance_km * 50.0)],
            "profile": [],
            "fallback_warnings": [
                f"No route provided — using flat-road approximation at 60 km/h, "
                f"{season_temp:.0f} °C ('{season_name}' seasonal average)"
            ],
            "route_fallback": True,
            "elevation_fallback": True,
            "weather_fallback": True,
        }
    else:
        raise HTTPException(400, "Provide route or daily_distance_km")

    return await run_in_threadpool(_predict_sync, req, db, route_info, session_id)
