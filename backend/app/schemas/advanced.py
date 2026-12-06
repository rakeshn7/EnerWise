from typing import Any, Dict, List, Literal, Optional
from pydantic import BaseModel, ConfigDict, Field

from app.schemas.common import UTCDatetime


# --- Events (Airport Flights & Hotel PMS) ---
class BuildingEventCreate(BaseModel):
    event_category: Literal["flight", "hotel_pms"]
    title: str = Field(min_length=2, max_length=180)
    flight_number: Optional[str] = Field(default=None, max_length=32)
    direction: Optional[Literal["arrival", "departure"]] = None
    terminal: Optional[str] = Field(default=None, max_length=48)
    delay_minutes: int = Field(default=0, ge=-60, le=720)
    pms_event_type: Optional[
        Literal["checkin_wave", "checkout_wave", "conference", "restaurant_peak", "lobby_surge"]
    ] = None
    room_occupancy_pct: Optional[float] = Field(default=None, ge=0.0, le=100.0)
    zone_code: Optional[str] = Field(default=None, max_length=64)
    scheduled_time: UTCDatetime
    expected_occupants: int = Field(ge=0, le=100000)
    notes: Optional[str] = Field(default=None, max_length=500)


class BuildingEventUpdate(BaseModel):
    title: Optional[str] = Field(default=None, min_length=2, max_length=180)
    flight_number: Optional[str] = Field(default=None, max_length=32)
    direction: Optional[Literal["arrival", "departure"]] = None
    terminal: Optional[str] = Field(default=None, max_length=48)
    delay_minutes: Optional[int] = Field(default=None, ge=-60, le=720)
    pms_event_type: Optional[
        Literal["checkin_wave", "checkout_wave", "conference", "restaurant_peak", "lobby_surge"]
    ] = None
    room_occupancy_pct: Optional[float] = Field(default=None, ge=0.0, le=100.0)
    zone_code: Optional[str] = Field(default=None, max_length=64)
    scheduled_time: Optional[UTCDatetime] = None
    expected_occupants: Optional[int] = Field(default=None, ge=0, le=100000)
    notes: Optional[str] = Field(default=None, max_length=500)


class BuildingEventResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    building_id: int
    event_category: str
    title: str
    flight_number: Optional[str] = None
    direction: Optional[str] = None
    terminal: Optional[str] = None
    delay_minutes: int
    pms_event_type: Optional[str] = None
    room_occupancy_pct: Optional[float] = None
    zone_code: Optional[str] = None
    scheduled_time: UTCDatetime
    estimated_time: UTCDatetime
    expected_occupants: int
    notes: Optional[str] = None
    is_simulated: bool
    created_at: UTCDatetime
    updated_at: UTCDatetime


# --- Pre-Conditioning ---
class PreconditioningRequest(BaseModel):
    building_id: int
    lookahead_hours: int = Field(default=12, ge=3, le=24)
    mode: Optional[Literal["automatic", "manual_approval", "disabled"]] = None


class PreconditioningPlanResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    building_id: int
    surge_event_id: Optional[int] = None
    surge_timestamp: UTCDatetime
    surge_occupants: int
    precondition_start: UTCDatetime
    precondition_end: UTCDatetime
    target_zones: List[str]
    recommended_setpoint_c: float
    expected_peak_kw_reduction: float
    expected_cost_savings: float
    tariff_at_precondition: float
    tariff_at_surge: float
    safety_status: str
    mode: str
    status: str
    explanation: str
    created_at: UTCDatetime


# --- Safety Shield ---
class SafetyValidateRequest(BaseModel):
    building_id: int
    source_controller: str = Field(default="MPC", max_length=32)
    proposed_setpoint_c: Optional[float] = None
    proposed_ventilation_pct: Optional[float] = None
    current_setpoint_c: Optional[float] = None
    indoor_temp_c: Optional[float] = None
    outdoor_temp_c: Optional[float] = None
    humidity_pct: Optional[float] = None
    occupancy_count: Optional[int] = None
    predicted_hvac_power_kw: Optional[float] = None


class SafetyValidationLogResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    building_id: int
    source_controller: str
    proposed_setpoint_c: float
    proposed_ventilation_pct: float
    final_setpoint_c: float
    final_ventilation_pct: float
    decision: str
    comfort_ok: bool
    ventilation_ok: bool
    equipment_ok: bool
    rate_of_change_ok: bool
    sensor_valid: bool
    reason: str
    created_at: UTCDatetime


# --- Reinforcement Learning (SAC) ---
class RLTrainRequest(BaseModel):
    building_id: int
    total_timesteps: int = Field(default=3000, ge=500, le=50000)
    seed: int = Field(default=42, ge=0, le=999999)


class RLEvaluateRequest(BaseModel):
    building_id: int
    episodes: int = Field(default=2, ge=1, le=10)
    seed: int = Field(default=123, ge=0, le=999999)


class RLStatusResponse(BaseModel):
    building_id: int
    dependencies_available: bool
    is_trained: bool
    algorithm: str
    latest_run_id: Optional[int] = None
    status: str
    model_path: Optional[str] = None
    mean_reward: Optional[float] = None
    std_reward: Optional[float] = None
    eval_mean_energy_kwh: Optional[float] = None
    eval_comfort_violations: Optional[int] = None
    reward_history: List[Dict[str, Any]] = []
    training_log: str = ""
    trained_at: Optional[UTCDatetime] = None


# --- Counterfactual Verification Twin ---
class VerificationRunRequest(BaseModel):
    building_id: int
    reporting_controller: Literal["MPC", "RL", "HYBRID"] = "HYBRID"
    duration_hours: int = Field(default=24, ge=6, le=72)
    seed: int = Field(default=42, ge=0, le=999999)


class VerificationCompareRequest(BaseModel):
    baseline_building_id: int
    reporting_building_id: int
    baseline_duration_hours: int
    reporting_duration_hours: int
    baseline_initial_temp_c: float
    reporting_initial_temp_c: float
    baseline_seed: int
    reporting_seed: int


class VerificationRunResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    building_id: int
    duration_hours: int
    baseline_controller: str
    reporting_controller: str
    seed: int
    start_time: UTCDatetime
    comparable: bool
    comparability_notes: str
    rbc_energy_kwh: float
    ai_energy_kwh: float
    energy_savings_kwh: float
    energy_savings_pct: float
    rbc_peak_kw: float
    ai_peak_kw: float
    peak_demand_reduction_kw: float
    rbc_cost: float
    ai_cost: float
    cost_savings: float
    rbc_co2_kg: float
    ai_co2_kg: float
    co2_reduction_kg: float
    rbc_avg_temp_c: float
    ai_avg_temp_c: float
    rbc_comfort_violations: int
    ai_comfort_violations: int
    rbc_vent_violations: int
    ai_vent_violations: int
    rbc_cycling_score: float
    ai_cycling_score: float
    forecast_mae_kw: Optional[float] = None
    methodology_notes: str
    hourly_comparison: List[Dict[str, Any]]
    created_at: UTCDatetime


class VerificationJobResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    job_id: str
    building_id: int
    reporting_controller: str
    duration_hours: int
    seed: int
    status: str
    progress_pct: int
    completed_steps: int
    total_steps: int
    deduplicated: bool = False
    verification_run_id: Optional[int] = None
    error_message: Optional[str] = None
    created_at: UTCDatetime
    started_at: Optional[UTCDatetime] = None
    completed_at: Optional[UTCDatetime] = None
    result: Optional[VerificationRunResponse] = None


# --- Human-in-the-Loop Approvals ---
class ApprovalActionRequest(BaseModel):
    override_setpoint_c: Optional[float] = None
    decision_notes: Optional[str] = Field(default=None, max_length=500)


class ApprovalResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    building_id: int
    source_type: str
    proposed_by_controller: str
    current_setpoint_c: float
    proposed_setpoint_c: float
    proposed_ventilation_pct: float
    override_setpoint_c: Optional[float] = None
    predicted_energy_impact_kwh: float
    predicted_cost_impact: float
    comfort_impact_notes: str
    safety_decision: str
    safety_reason: str
    explanation: str
    status: str
    reviewer_email: Optional[str] = None
    decision_notes: Optional[str] = None
    reviewed_at: Optional[UTCDatetime] = None
    created_at: UTCDatetime


# --- Reports ---
class ReportGenerateRequest(BaseModel):
    controller_filter: str = "ALL"
    start_date: Optional[UTCDatetime] = None
    end_date: Optional[UTCDatetime] = None
    verification_run_id: Optional[int] = None


class PerformanceReportResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    building_id: int
    title: str
    controller_filter: str
    verification_run_id: Optional[int] = None
    start_date: UTCDatetime
    end_date: UTCDatetime
    summary: Dict[str, Any]
    created_by_email: str
    created_at: UTCDatetime
