from datetime import datetime
from typing import Optional

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.api.deps import (
    get_building_or_404,
    get_building_settings_or_create,
    get_current_user,
)
from app.database.session import get_db
from app.models.user import User
from app.schemas.analytics import AnalyticsSeriesResponse, AnalyticsSummaryResponse
from app.services.analytics_service import (
    build_analytics_series,
    build_analytics_summary,
)

router = APIRouter(prefix="/analytics", tags=["Analytics"])


@router.get(
    "/summary/{building_id}",
    response_model=AnalyticsSummaryResponse,
    summary="Get energy, peak demand, cost, emissions, and savings summary",
)
def get_summary(
    building_id: int,
    period_hours: int = Query(default=24, ge=1, le=720),
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
):
    building = get_building_or_404(db, building_id)
    settings = get_building_settings_or_create(db, building)
    return build_analytics_summary(db, building, settings, period_hours=period_hours)


@router.get(
    "/energy/{building_id}",
    response_model=AnalyticsSeriesResponse,
    summary="Get hourly and daily energy consumption vs RBC counterfactual",
)
def get_energy_analytics(
    building_id: int,
    start_date: Optional[datetime] = Query(default=None),
    end_date: Optional[datetime] = Query(default=None),
    controller: Optional[str] = Query(default=None),
    limit: int = Query(default=168, ge=1, le=720),
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
):
    get_building_or_404(db, building_id)
    return build_analytics_series(
        db, building_id, start_dt=start_date, end_dt=end_date, controller=controller, limit=limit
    )


@router.get(
    "/cost/{building_id}",
    response_model=dict,
    summary="Get electricity cost trends and savings vs baseline RBC",
)
def get_cost_analytics(
    building_id: int,
    start_date: Optional[datetime] = Query(default=None),
    end_date: Optional[datetime] = Query(default=None),
    controller: Optional[str] = Query(default=None),
    limit: int = Query(default=168, ge=1, le=720),
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
):
    get_building_or_404(db, building_id)
    series = build_analytics_series(
        db, building_id, start_dt=start_date, end_dt=end_date, controller=controller, limit=limit
    )
    total_cost = round(sum(p.energy_cost for p in series.hourly_points), 2)
    baseline_cost = round(sum(p.baseline_rbc_cost for p in series.hourly_points), 2)
    return {
        "building_id": building_id,
        "total_cost": total_cost,
        "baseline_rbc_cost": baseline_cost,
        "cost_savings": round(baseline_cost - total_cost, 2),
        "hourly_points": [
            {
                "recorded_at": p.recorded_at.isoformat(),
                "energy_cost": p.energy_cost,
                "baseline_rbc_cost": p.baseline_rbc_cost,
                "tariff_per_kwh": p.tariff_per_kwh,
                "controller_mode": p.controller_mode,
            }
            for p in series.hourly_points
        ],
        "daily_points": [d.model_dump(mode="json") for d in series.daily_points],
    }


@router.get(
    "/emissions/{building_id}",
    response_model=dict,
    summary="Get estimated CO2 emissions trends and reductions",
)
def get_emissions_analytics(
    building_id: int,
    start_date: Optional[datetime] = Query(default=None),
    end_date: Optional[datetime] = Query(default=None),
    controller: Optional[str] = Query(default=None),
    limit: int = Query(default=168, ge=1, le=720),
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
):
    building = get_building_or_404(db, building_id)
    settings = get_building_settings_or_create(db, building)
    series = build_analytics_series(
        db, building_id, start_dt=start_date, end_dt=end_date, controller=controller, limit=limit
    )
    total_co2 = round(sum(p.co2_emissions_kg for p in series.hourly_points), 2)
    baseline_co2 = round(sum(p.baseline_rbc_co2_kg for p in series.hourly_points), 2)
    return {
        "building_id": building_id,
        "grid_emission_factor_kg_per_kwh": settings.grid_emission_factor_kg_per_kwh,
        "total_co2_kg": total_co2,
        "baseline_rbc_co2_kg": baseline_co2,
        "co2_savings_kg": round(baseline_co2 - total_co2, 2),
        "hourly_points": [
            {
                "recorded_at": p.recorded_at.isoformat(),
                "co2_emissions_kg": p.co2_emissions_kg,
                "baseline_rbc_co2_kg": p.baseline_rbc_co2_kg,
                "energy_kwh": p.energy_kwh,
            }
            for p in series.hourly_points
        ],
        "daily_points": [d.model_dump(mode="json") for d in series.daily_points],
    }
