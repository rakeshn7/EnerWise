from typing import List, Literal, Optional
from pydantic import BaseModel, ConfigDict, Field

from app.schemas.common import UTCDatetime


class SensorReadingResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    building_id: int
    zone_id: Optional[int] = None
    zone_key: str
    recorded_at: UTCDatetime
    indoor_temp_c: float
    outdoor_temp_c: float
    humidity_pct: float
    co2_ppm: float
    occupancy_count: int
    hvac_setpoint_c: float
    hvac_status: str
    hvac_power_kw: float
    total_power_kw: float
    tariff_per_kwh: float
    is_simulated: bool


class OccupancyEventResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    building_id: int
    recorded_at: UTCDatetime
    occupancy_count: int
    occupancy_ratio: float
    event_type: str
    event_label: Optional[str] = None
    is_forecast: bool
    is_simulated: bool


class MonitoringCurrentResponse(BaseModel):
    building_id: int
    building_name: str
    building_type: str
    data_source_label: str
    is_simulated: bool
    simulation_status: str
    current_reading: SensorReadingResponse
    latest_event_label: Optional[str] = None
    comfort_temp_min_c: float
    comfort_temp_max_c: float
    safety_status: str
    active_controller_mode: str
    zone_breakdown: List[dict]


class SimulationStartRequest(BaseModel):
    building_id: int
    speed_multiplier: float = Field(default=1.0, ge=0.25, le=60.0)
    steps_to_advance: int = Field(default=1, ge=1, le=48)
    seed: Optional[int] = Field(default=None, ge=0, le=999999)


class SimulationStopRequest(BaseModel):
    building_id: int


class SimulationStatusResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    building_id: int
    status: str
    speed_multiplier: float
    seed: int
    current_sim_time: UTCDatetime
    current_indoor_temp_c: float
    current_setpoint_c: float
    step_count: int
    started_at: Optional[UTCDatetime] = None
    stopped_at: Optional[UTCDatetime] = None
    is_simulated: bool = True


class ForecastGenerateRequest(BaseModel):
    building_id: int
    horizon_hours: Literal[6, 12, 24] = 12


class ForecastPointResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    target_timestamp: UTCDatetime
    predicted_kw: float
    lower_bound_kw: float
    upper_bound_kw: float
    actual_kw: Optional[float] = None
    predicted_outdoor_temp_c: float
    predicted_occupancy: int
    tariff_per_kwh: float


class ForecastBatchResponse(BaseModel):
    building_id: int
    run_batch_id: str
    horizon_hours: int
    model_name: str
    generated_at: UTCDatetime
    mae_kw: Optional[float] = None
    rmse_kw: Optional[float] = None
    mape_pct: Optional[float] = None
    training_samples_used: int = 0
    points: List[ForecastPointResponse]


class OptimizationRunRequest(BaseModel):
    building_id: int
    controller_mode: Literal["RBC", "MPC", "RL", "HYBRID"] = "MPC"
    horizon_hours: Optional[int] = Field(default=None, ge=1, le=24)
    apply_to_building: bool = True


class OptimizationTrajectoryStep(BaseModel):
    step_hour: int
    timestamp: UTCDatetime
    outdoor_temp_c: float
    occupancy_count: int
    tariff_per_kwh: float
    rbc_setpoint_c: float
    mpc_setpoint_c: float
    rbc_indoor_temp_c: float
    mpc_indoor_temp_c: float
    rbc_power_kw: float
    mpc_power_kw: float
    ventilation_pct: float


class OptimizationRunResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    building_id: int
    requested_mode: str
    actual_mode: str
    fallback_triggered: bool
    fallback_reason: Optional[str] = None
    horizon_hours: int
    solver_status: str
    objective_value: float
    predicted_energy_kwh: float
    baseline_rbc_energy_kwh: float
    estimated_cost: float
    baseline_rbc_cost: float
    estimated_savings_kwh: float
    estimated_savings_cost: float
    estimated_co2_saved_kg: float
    current_setpoint_c: float
    recommended_setpoint_c: float
    comfort_constraint_ok: bool
    ventilation_constraint_ok: bool
    equipment_constraint_ok: bool
    safety_status: str
    explanation: str
    trajectory: List[OptimizationTrajectoryStep]
    created_at: UTCDatetime


class HVACControlActionResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    building_id: int
    optimization_run_id: Optional[int] = None
    controller_type: str
    current_setpoint_c: float
    recommended_setpoint_c: float
    applied_setpoint_c: float
    hvac_mode: str
    ventilation_pct: float
    predicted_demand_kw: float
    estimated_cost: float
    comfort_constraint_ok: bool
    ventilation_constraint_ok: bool
    equipment_constraint_ok: bool
    safety_status: str
    reason: str
    created_at: UTCDatetime


class SystemAlertResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    building_id: int
    severity: str
    category: str
    title: str
    message: str
    is_resolved: bool
    resolved_at: Optional[UTCDatetime] = None
    created_at: UTCDatetime
