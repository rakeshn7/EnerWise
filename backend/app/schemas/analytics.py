from typing import List, Optional
from pydantic import BaseModel

from app.schemas.common import UTCDatetime


class AnalyticsSummaryResponse(BaseModel):
    building_id: int
    building_name: str
    building_type: str
    period_hours: int
    total_energy_kwh: float
    baseline_rbc_energy_kwh: float
    energy_savings_kwh: float
    energy_savings_pct: float
    peak_demand_kw: float
    average_power_kw: float
    total_cost: float
    baseline_rbc_cost: float
    cost_savings: float
    total_co2_kg: float
    baseline_rbc_co2_kg: float
    co2_savings_kg: float
    grid_emission_factor: float
    current_power_kw: float
    predicted_next_hour_kw: float
    current_occupancy: int
    active_controller_mode: str
    hvac_status: str
    safety_status: str
    is_simulated: bool


class EnergyTimeseriesPoint(BaseModel):
    recorded_at: UTCDatetime
    power_kw: float
    energy_kwh: float
    hvac_power_kw: float
    non_hvac_power_kw: float
    baseline_rbc_energy_kwh: float
    energy_cost: float
    baseline_rbc_cost: float
    co2_emissions_kg: float
    baseline_rbc_co2_kg: float
    tariff_per_kwh: float
    controller_mode: str


class DailyTrendPoint(BaseModel):
    date: str
    energy_kwh: float
    baseline_rbc_energy_kwh: float
    peak_demand_kw: float
    energy_cost: float
    baseline_rbc_cost: float
    co2_emissions_kg: float


class AnalyticsSeriesResponse(BaseModel):
    building_id: int
    records_count: int
    hourly_points: List[EnergyTimeseriesPoint]
    daily_points: List[DailyTrendPoint]
