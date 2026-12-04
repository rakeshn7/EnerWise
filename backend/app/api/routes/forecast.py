import uuid
from datetime import datetime
from typing import List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from sqlalchemy import desc, select
from sqlalchemy.orm import Session

from app.api.deps import (
    authorize_building_access,
    get_building_settings_or_create,
    get_current_user,
)
from app.core.rate_limit import expensive_op_limiter
from app.core.security import ensure_utc, utc_now
from app.database.session import get_db
from app.forecasting.forecaster import EnergyDemandForecaster, compute_forecast_metrics
from app.models.energy import EnergyConsumptionRecord, EnergyForecast
from app.models.telemetry import SensorReading
from app.models.user import User
from app.schemas.operations import (
    ForecastBatchResponse,
    ForecastGenerateRequest,
    ForecastPointResponse,
)
from app.simulation.engine import is_hour_operating
from app.simulation.interface import SimulationObservation

router = APIRouter(prefix="/forecast", tags=["Forecasting"])


def _readings_to_observations(
    readings: List[SensorReading], start_hour: int, end_hour: int
) -> List[SimulationObservation]:
    obs_list: List[SimulationObservation] = []
    for r in readings:
        ts = ensure_utc(r.recorded_at)
        obs_list.append(
            SimulationObservation(
                recorded_at=ts,
                indoor_temp_c=r.indoor_temp_c,
                outdoor_temp_c=r.outdoor_temp_c,
                humidity_pct=r.humidity_pct,
                co2_ppm=r.co2_ppm,
                occupancy_count=r.occupancy_count,
                hvac_setpoint_c=r.hvac_setpoint_c,
                hvac_status=r.hvac_status,
                hvac_power_kw=r.hvac_power_kw,
                non_hvac_power_kw=round(max(0.0, r.total_power_kw - r.hvac_power_kw), 2),
                total_power_kw=r.total_power_kw,
                tariff_per_kwh=r.tariff_per_kwh,
                is_operating=is_hour_operating(ts.hour, start_hour, end_hour),
            )
        )
    return obs_list


@router.post(
    "/generate",
    response_model=ForecastBatchResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Generate a 6-hour, 12-hour, or 24-hour energy demand forecast",
)
def generate_forecast(
    payload: ForecastGenerateRequest,
    request: Request,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    building = authorize_building_access(
        db, payload.building_id, current_user, require_write=True, request=request
    )
    if not expensive_op_limiter.allow(f"forecast:{current_user.id}"):
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Forecast generation rate limit exceeded. Please wait briefly before retrying.",
        )
    settings = get_building_settings_or_create(db, building)

    readings = list(
        reversed(
            db.scalars(
                select(SensorReading)
                .where(SensorReading.building_id == building.id)
                .order_by(desc(SensorReading.recorded_at))
                .limit(240)
            ).all()
        )
    )
    if not readings:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="No historical telemetry available yet. Start simulation first.",
        )

    obs_history = _readings_to_observations(
        readings, building.operating_start_hour, building.operating_end_hour
    )
    from app.services.events_service import (
        compute_event_aware_disturbances,
        ensure_default_events_seeded,
    )

    ensure_default_events_seeded(db, building)
    event_disturbances = compute_event_aware_disturbances(
        db,
        building,
        settings,
        start_time=obs_history[-1].recorded_at,
        horizon_hours=payload.horizon_hours,
    )
    forecaster = EnergyDemandForecaster(building, settings)
    output = forecaster.forecast(
        obs_history,
        horizon_hours=payload.horizon_hours,
        override_disturbances=event_disturbances,
    )

    batch_id = str(uuid.uuid4())
    generated_at = utc_now()
    saved_rows: List[EnergyForecast] = []

    for pt in output.points:
        row = EnergyForecast(
            building_id=building.id,
            run_batch_id=batch_id,
            horizon_hours=output.horizon_hours,
            model_name=output.model_name,
            generated_at=generated_at,
            target_timestamp=pt.target_timestamp,
            predicted_kw=pt.predicted_kw,
            lower_bound_kw=pt.lower_bound_kw,
            upper_bound_kw=pt.upper_bound_kw,
            predicted_outdoor_temp_c=pt.predicted_outdoor_temp_c,
            predicted_occupancy=pt.predicted_occupancy,
            tariff_per_kwh=pt.tariff_per_kwh,
            mae_kw=output.mae_kw,
            rmse_kw=output.rmse_kw,
            mape_pct=output.mape_pct,
        )
        db.add(row)
        saved_rows.append(row)

    db.commit()
    for row in saved_rows:
        db.refresh(row)

    return ForecastBatchResponse(
        building_id=building.id,
        run_batch_id=batch_id,
        horizon_hours=output.horizon_hours,
        model_name=output.model_name,
        generated_at=generated_at,
        mae_kw=output.mae_kw,
        rmse_kw=output.rmse_kw,
        mape_pct=output.mape_pct,
        training_samples_used=output.training_samples_used,
        points=[ForecastPointResponse.model_validate(r) for r in saved_rows],
    )


@router.get(
    "/{building_id}",
    response_model=ForecastBatchResponse,
    summary="Get the latest stored forecast batch for a building",
)
def get_latest_forecast(
    building_id: int,
    request: Request,
    horizon_hours: Optional[int] = Query(default=None),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    building = authorize_building_access(
        db, building_id, current_user, require_write=False, request=request
    )

    stmt = select(EnergyForecast).where(EnergyForecast.building_id == building.id)
    if horizon_hours is not None:
        stmt = stmt.where(EnergyForecast.horizon_hours == horizon_hours)

    latest_row = db.scalar(
        stmt.order_by(desc(EnergyForecast.generated_at), desc(EnergyForecast.id)).limit(1)
    )
    if latest_row is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="No forecast found for this building yet. Generate a forecast first.",
        )

    batch_rows = list(
        db.scalars(
            select(EnergyForecast)
            .where(EnergyForecast.run_batch_id == latest_row.run_batch_id)
            .order_by(EnergyForecast.target_timestamp)
        ).all()
    )

    # Enrich with actual observed power if simulation has progressed past forecasted times
    target_times = [ensure_utc(r.target_timestamp) for r in batch_rows]
    actuals_rows = db.scalars(
        select(EnergyConsumptionRecord).where(
            EnergyConsumptionRecord.building_id == building.id,
            EnergyConsumptionRecord.recorded_at >= min(target_times),
            EnergyConsumptionRecord.recorded_at <= max(target_times),
        )
    ).all()
    actual_by_time = {ensure_utc(a.recorded_at): a.power_kw for a in actuals_rows}

    matched_actuals: List[float] = []
    matched_preds: List[float] = []
    for r in batch_rows:
        ts = ensure_utc(r.target_timestamp)
        if ts in actual_by_time:
            r.actual_kw = actual_by_time[ts]
            matched_actuals.append(actual_by_time[ts])
            matched_preds.append(r.predicted_kw)

    mae_kw = latest_row.mae_kw
    rmse_kw = latest_row.rmse_kw
    mape_pct = latest_row.mape_pct
    if matched_actuals:
        live_metrics = compute_forecast_metrics(matched_actuals, matched_preds)
        mae_kw = live_metrics["mae_kw"]
        rmse_kw = live_metrics["rmse_kw"]
        mape_pct = live_metrics["mape_pct"]

    return ForecastBatchResponse(
        building_id=building.id,
        run_batch_id=latest_row.run_batch_id,
        horizon_hours=latest_row.horizon_hours,
        model_name=latest_row.model_name,
        generated_at=ensure_utc(latest_row.generated_at),
        mae_kw=mae_kw,
        rmse_kw=rmse_kw,
        mape_pct=mape_pct,
        training_samples_used=0,
        points=[ForecastPointResponse.model_validate(r) for r in batch_rows],
    )
