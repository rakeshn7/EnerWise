from collections import defaultdict
from datetime import datetime, timedelta
from typing import Dict, List, Optional

from sqlalchemy import desc, select
from sqlalchemy.orm import Session

from app.core.security import ensure_utc, utc_now
from app.models.building import Building, BuildingSettings
from app.models.energy import EnergyConsumptionRecord, EnergyForecast
from app.models.operations import HVACControlAction
from app.models.telemetry import SensorReading
from app.schemas.analytics import (
    AnalyticsSeriesResponse,
    AnalyticsSummaryResponse,
    DailyTrendPoint,
    EnergyTimeseriesPoint,
)
from app.services.calculations import compute_peak_demand_kw


def build_analytics_summary(
    db: Session,
    building: Building,
    settings: BuildingSettings,
    period_hours: int = 24,
) -> AnalyticsSummaryResponse:
    latest_energy = db.scalar(
        select(EnergyConsumptionRecord)
        .where(EnergyConsumptionRecord.building_id == building.id)
        .order_by(desc(EnergyConsumptionRecord.recorded_at))
        .limit(1)
    )
    anchor_time = (
        ensure_utc(latest_energy.recorded_at) if latest_energy is not None else utc_now()
    )
    window_start = anchor_time - timedelta(hours=period_hours)

    records = db.scalars(
        select(EnergyConsumptionRecord)
        .where(
            EnergyConsumptionRecord.building_id == building.id,
            EnergyConsumptionRecord.recorded_at > window_start,
        )
        .order_by(EnergyConsumptionRecord.recorded_at)
    ).all()

    total_energy = round(sum(r.energy_kwh for r in records), 2)
    baseline_energy = round(sum(r.baseline_rbc_energy_kwh for r in records), 2)
    savings_kwh = round(baseline_energy - total_energy, 2)
    savings_pct = (
        round((savings_kwh / baseline_energy) * 100.0, 2)
        if baseline_energy > 0
        else 0.0
    )

    peak_kw = compute_peak_demand_kw([r.power_kw for r in records])
    avg_kw = (
        round(sum(r.power_kw for r in records) / len(records), 2) if records else 0.0
    )
    total_cost = round(sum(r.energy_cost for r in records), 2)
    baseline_cost = round(sum(r.baseline_rbc_cost for r in records), 2)
    cost_savings = round(baseline_cost - total_cost, 2)
    total_co2 = round(sum(r.co2_emissions_kg for r in records), 2)
    baseline_co2 = round(sum(r.baseline_rbc_co2_kg for r in records), 2)
    co2_savings = round(baseline_co2 - total_co2, 2)

    latest_sensor = db.scalar(
        select(SensorReading)
        .where(SensorReading.building_id == building.id)
        .order_by(desc(SensorReading.recorded_at))
        .limit(1)
    )
    latest_forecast = db.scalar(
        select(EnergyForecast)
        .where(EnergyForecast.building_id == building.id)
        .order_by(desc(EnergyForecast.generated_at), EnergyForecast.target_timestamp)
        .limit(1)
    )
    latest_action = db.scalar(
        select(HVACControlAction)
        .where(HVACControlAction.building_id == building.id)
        .order_by(desc(HVACControlAction.created_at))
        .limit(1)
    )

    current_kw = latest_sensor.total_power_kw if latest_sensor else 0.0
    predicted_next_kw = (
        latest_forecast.predicted_kw if latest_forecast else current_kw
    )

    return AnalyticsSummaryResponse(
        building_id=building.id,
        building_name=building.name,
        building_type=building.building_type,
        period_hours=period_hours,
        total_energy_kwh=total_energy,
        baseline_rbc_energy_kwh=baseline_energy,
        energy_savings_kwh=savings_kwh,
        energy_savings_pct=savings_pct,
        peak_demand_kw=round(peak_kw, 2),
        average_power_kw=avg_kw,
        total_cost=total_cost,
        baseline_rbc_cost=baseline_cost,
        cost_savings=cost_savings,
        total_co2_kg=total_co2,
        baseline_rbc_co2_kg=baseline_co2,
        co2_savings_kg=co2_savings,
        grid_emission_factor=settings.grid_emission_factor_kg_per_kwh,
        current_power_kw=round(current_kw, 2),
        predicted_next_hour_kw=round(predicted_next_kw, 2),
        current_occupancy=latest_sensor.occupancy_count if latest_sensor else 0,
        active_controller_mode=settings.active_controller_mode,
        hvac_status=latest_sensor.hvac_status if latest_sensor else "eco_standby",
        safety_status=latest_action.safety_status if latest_action else "PASSED",
        is_simulated=True,
    )


def build_analytics_series(
    db: Session,
    building_id: int,
    start_dt: Optional[datetime] = None,
    end_dt: Optional[datetime] = None,
    controller: Optional[str] = None,
    limit: int = 240,
) -> AnalyticsSeriesResponse:
    stmt = select(EnergyConsumptionRecord).where(
        EnergyConsumptionRecord.building_id == building_id
    )
    if start_dt is not None:
        stmt = stmt.where(EnergyConsumptionRecord.recorded_at >= ensure_utc(start_dt))
    if end_dt is not None:
        stmt = stmt.where(EnergyConsumptionRecord.recorded_at <= ensure_utc(end_dt))
    if controller and controller.upper() in {"RBC", "MPC", "RL", "HYBRID"}:
        stmt = stmt.where(EnergyConsumptionRecord.controller_mode == controller.upper())

    stmt = stmt.order_by(desc(EnergyConsumptionRecord.recorded_at)).limit(limit)
    rows = list(reversed(db.scalars(stmt).all()))

    hourly: List[EnergyTimeseriesPoint] = []
    daily_agg: Dict[str, dict] = defaultdict(
        lambda: {
            "energy_kwh": 0.0,
            "baseline_rbc_energy_kwh": 0.0,
            "peak_demand_kw": 0.0,
            "energy_cost": 0.0,
            "baseline_rbc_cost": 0.0,
            "co2_emissions_kg": 0.0,
        }
    )

    for r in rows:
        ts = ensure_utc(r.recorded_at)
        hourly.append(
            EnergyTimeseriesPoint(
                recorded_at=ts,
                power_kw=r.power_kw,
                energy_kwh=r.energy_kwh,
                hvac_power_kw=r.hvac_power_kw,
                non_hvac_power_kw=r.non_hvac_power_kw,
                baseline_rbc_energy_kwh=r.baseline_rbc_energy_kwh,
                energy_cost=r.energy_cost,
                baseline_rbc_cost=r.baseline_rbc_cost,
                co2_emissions_kg=r.co2_emissions_kg,
                baseline_rbc_co2_kg=r.baseline_rbc_co2_kg,
                tariff_per_kwh=r.tariff_per_kwh,
                controller_mode=r.controller_mode,
            )
        )
        day_key = ts.strftime("%Y-%m-%d")
        bucket = daily_agg[day_key]
        bucket["energy_kwh"] += r.energy_kwh
        bucket["baseline_rbc_energy_kwh"] += r.baseline_rbc_energy_kwh
        bucket["peak_demand_kw"] = max(bucket["peak_demand_kw"], r.power_kw)
        bucket["energy_cost"] += r.energy_cost
        bucket["baseline_rbc_cost"] += r.baseline_rbc_cost
        bucket["co2_emissions_kg"] += r.co2_emissions_kg

    daily_points = [
        DailyTrendPoint(
            date=day_key,
            energy_kwh=round(vals["energy_kwh"], 2),
            baseline_rbc_energy_kwh=round(vals["baseline_rbc_energy_kwh"], 2),
            peak_demand_kw=round(vals["peak_demand_kw"], 2),
            energy_cost=round(vals["energy_cost"], 2),
            baseline_rbc_cost=round(vals["baseline_rbc_cost"], 2),
            co2_emissions_kg=round(vals["co2_emissions_kg"], 2),
        )
        for day_key, vals in sorted(daily_agg.items())
    ]

    return AnalyticsSeriesResponse(
        building_id=building_id,
        records_count=len(hourly),
        hourly_points=hourly,
        daily_points=daily_points,
    )
