from datetime import datetime
from typing import Optional

from sqlalchemy import Boolean, DateTime, Float, ForeignKey, Index, Integer, String, Text, text
from sqlalchemy.orm import Mapped, mapped_column

from app.core.security import utc_now
from app.database.base import Base


class BuildingEvent(Base):
    """Simulated Airport Flight Schedule or Hotel PMS occupancy event."""

    __tablename__ = "building_events"
    __table_args__ = (
        Index("ix_building_events_building_time", "building_id", "estimated_time"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    building_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("buildings.id", ondelete="CASCADE"), index=True, nullable=False
    )
    event_category: Mapped[str] = mapped_column(
        String(24), nullable=False
    )  # flight | hotel_pms
    title: Mapped[str] = mapped_column(String(180), nullable=False)
    flight_number: Mapped[Optional[str]] = mapped_column(String(32), nullable=True)
    direction: Mapped[Optional[str]] = mapped_column(
        String(16), nullable=True
    )  # arrival | departure
    terminal: Mapped[Optional[str]] = mapped_column(String(48), nullable=True)
    delay_minutes: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    pms_event_type: Mapped[Optional[str]] = mapped_column(
        String(32), nullable=True
    )  # checkin_wave | checkout_wave | conference | restaurant_peak | lobby_surge
    room_occupancy_pct: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    zone_code: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    scheduled_time: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False
    )
    estimated_time: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), index=True, nullable=False
    )
    expected_occupants: Mapped[int] = mapped_column(Integer, nullable=False)
    notes: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    is_simulated: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, onupdate=utc_now, nullable=False
    )


class PreconditioningPlan(Base):
    """Surge-aware pre-conditioning schedule recommendation."""

    __tablename__ = "preconditioning_plans"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    building_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("buildings.id", ondelete="CASCADE"), index=True, nullable=False
    )
    surge_event_id: Mapped[Optional[int]] = mapped_column(
        Integer, ForeignKey("building_events.id", ondelete="SET NULL"), nullable=True
    )
    surge_timestamp: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    surge_occupants: Mapped[int] = mapped_column(Integer, nullable=False)
    precondition_start: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    precondition_end: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    target_zones_json: Mapped[str] = mapped_column(Text, nullable=False)
    recommended_setpoint_c: Mapped[float] = mapped_column(Float, nullable=False)
    expected_peak_kw_reduction: Mapped[float] = mapped_column(Float, nullable=False)
    expected_cost_savings: Mapped[float] = mapped_column(Float, nullable=False)
    tariff_at_precondition: Mapped[float] = mapped_column(Float, nullable=False)
    tariff_at_surge: Mapped[float] = mapped_column(Float, nullable=False)
    safety_status: Mapped[str] = mapped_column(String(32), nullable=False)
    mode: Mapped[str] = mapped_column(String(24), nullable=False)
    status: Mapped[str] = mapped_column(String(24), default="recommended", nullable=False)
    explanation: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, index=True, nullable=False
    )


class SafetyValidationLog(Base):
    """Independent deterministic safety shield audit record."""

    __tablename__ = "safety_validation_logs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    building_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("buildings.id", ondelete="CASCADE"), index=True, nullable=False
    )
    source_controller: Mapped[str] = mapped_column(String(32), nullable=False)
    proposed_setpoint_c: Mapped[float] = mapped_column(Float, nullable=False)
    proposed_ventilation_pct: Mapped[float] = mapped_column(Float, nullable=False)
    final_setpoint_c: Mapped[float] = mapped_column(Float, nullable=False)
    final_ventilation_pct: Mapped[float] = mapped_column(Float, nullable=False)
    decision: Mapped[str] = mapped_column(
        String(32), nullable=False
    )  # PERMITTED | CORRECTED | REJECTED | FALLBACK_TO_RBC
    comfort_ok: Mapped[bool] = mapped_column(Boolean, nullable=False)
    ventilation_ok: Mapped[bool] = mapped_column(Boolean, nullable=False)
    equipment_ok: Mapped[bool] = mapped_column(Boolean, nullable=False)
    rate_of_change_ok: Mapped[bool] = mapped_column(Boolean, nullable=False)
    sensor_valid: Mapped[bool] = mapped_column(Boolean, nullable=False)
    reason: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, index=True, nullable=False
    )


class RLTrainingRun(Base):
    """Reproducible Stable-Baselines3 SAC training & evaluation run."""

    __tablename__ = "rl_training_runs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    building_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("buildings.id", ondelete="CASCADE"), index=True, nullable=False
    )
    algorithm: Mapped[str] = mapped_column(String(32), default="SAC", nullable=False)
    seed: Mapped[int] = mapped_column(Integer, default=42, nullable=False)
    total_timesteps: Mapped[int] = mapped_column(Integer, nullable=False)
    status: Mapped[str] = mapped_column(String(24), nullable=False)
    model_path: Mapped[str] = mapped_column(String(255), nullable=False)
    mean_reward: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    std_reward: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    eval_mean_energy_kwh: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    eval_comfort_violations: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    reward_history_json: Mapped[str] = mapped_column(Text, default="[]", nullable=False)
    training_log: Mapped[str] = mapped_column(Text, default="", nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, index=True, nullable=False
    )
    completed_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True
    )


class VerificationRun(Base):
    """IPMVP-style counterfactual dual-simulation twin result (RBC vs AI)."""

    __tablename__ = "verification_runs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    building_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("buildings.id", ondelete="CASCADE"), index=True, nullable=False
    )
    duration_hours: Mapped[int] = mapped_column(Integer, nullable=False)
    baseline_controller: Mapped[str] = mapped_column(String(24), default="RBC", nullable=False)
    reporting_controller: Mapped[str] = mapped_column(String(24), nullable=False)
    seed: Mapped[int] = mapped_column(Integer, default=42, nullable=False)
    start_time: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    comparable: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    comparability_notes: Mapped[str] = mapped_column(Text, nullable=False)
    rbc_energy_kwh: Mapped[float] = mapped_column(Float, nullable=False)
    ai_energy_kwh: Mapped[float] = mapped_column(Float, nullable=False)
    energy_savings_kwh: Mapped[float] = mapped_column(Float, nullable=False)
    energy_savings_pct: Mapped[float] = mapped_column(Float, nullable=False)
    rbc_peak_kw: Mapped[float] = mapped_column(Float, nullable=False)
    ai_peak_kw: Mapped[float] = mapped_column(Float, nullable=False)
    peak_demand_reduction_kw: Mapped[float] = mapped_column(Float, nullable=False)
    rbc_cost: Mapped[float] = mapped_column(Float, nullable=False)
    ai_cost: Mapped[float] = mapped_column(Float, nullable=False)
    cost_savings: Mapped[float] = mapped_column(Float, nullable=False)
    rbc_co2_kg: Mapped[float] = mapped_column(Float, nullable=False)
    ai_co2_kg: Mapped[float] = mapped_column(Float, nullable=False)
    co2_reduction_kg: Mapped[float] = mapped_column(Float, nullable=False)
    rbc_avg_temp_c: Mapped[float] = mapped_column(Float, nullable=False)
    ai_avg_temp_c: Mapped[float] = mapped_column(Float, nullable=False)
    rbc_comfort_violations: Mapped[int] = mapped_column(Integer, nullable=False)
    ai_comfort_violations: Mapped[int] = mapped_column(Integer, nullable=False)
    rbc_vent_violations: Mapped[int] = mapped_column(Integer, nullable=False)
    ai_vent_violations: Mapped[int] = mapped_column(Integer, nullable=False)
    rbc_cycling_score: Mapped[float] = mapped_column(Float, nullable=False)
    ai_cycling_score: Mapped[float] = mapped_column(Float, nullable=False)
    forecast_mae_kw: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    methodology_notes: Mapped[str] = mapped_column(Text, nullable=False)
    hourly_comparison_json: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, index=True, nullable=False
    )


class ControlApprovalRequest(Base):
    """Human-in-the-loop approval and safety-bounded manual override queue."""

    __tablename__ = "control_approval_requests"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    building_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("buildings.id", ondelete="CASCADE"), index=True, nullable=False
    )
    source_type: Mapped[str] = mapped_column(String(32), nullable=False)
    proposed_by_controller: Mapped[str] = mapped_column(String(32), nullable=False)
    current_setpoint_c: Mapped[float] = mapped_column(Float, nullable=False)
    proposed_setpoint_c: Mapped[float] = mapped_column(Float, nullable=False)
    proposed_ventilation_pct: Mapped[float] = mapped_column(Float, nullable=False)
    override_setpoint_c: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    predicted_energy_impact_kwh: Mapped[float] = mapped_column(Float, nullable=False)
    predicted_cost_impact: Mapped[float] = mapped_column(Float, nullable=False)
    comfort_impact_notes: Mapped[str] = mapped_column(Text, nullable=False)
    safety_decision: Mapped[str] = mapped_column(String(32), nullable=False)
    safety_reason: Mapped[str] = mapped_column(Text, nullable=False)
    explanation: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(
        String(24), default="pending", index=True, nullable=False
    )  # pending | approved | overridden | rejected
    reviewed_by_user_id: Mapped[Optional[int]] = mapped_column(
        Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    reviewer_email: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    decision_notes: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    reviewed_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, index=True, nullable=False
    )


class PerformanceReport(Base):
    """Generated performance and counterfactual savings verification report."""

    __tablename__ = "performance_reports"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    building_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("buildings.id", ondelete="CASCADE"), index=True, nullable=False
    )
    title: Mapped[str] = mapped_column(String(180), nullable=False)
    controller_filter: Mapped[str] = mapped_column(String(32), default="ALL", nullable=False)
    verification_run_id: Mapped[Optional[int]] = mapped_column(
        Integer, ForeignKey("verification_runs.id", ondelete="SET NULL"), nullable=True
    )
    start_date: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    end_date: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    summary_json: Mapped[str] = mapped_column(Text, nullable=False)
    csv_content: Mapped[str] = mapped_column(Text, nullable=False)
    created_by_email: Mapped[str] = mapped_column(String(255), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, index=True, nullable=False
    )


class VerificationJob(Base):
    """Persisted background job state for long-running counterfactual verification runs."""

    __tablename__ = "verification_jobs"
    __table_args__ = (
        Index("ix_verification_jobs_building_status", "building_id", "status", "created_at"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, index=True)
    building_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("buildings.id", ondelete="CASCADE"), index=True, nullable=False
    )
    requested_by_user_id: Mapped[Optional[int]] = mapped_column(
        Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    reporting_controller: Mapped[str] = mapped_column(String(24), nullable=False)
    duration_hours: Mapped[int] = mapped_column(Integer, nullable=False)
    seed: Mapped[int] = mapped_column(Integer, nullable=False)
    status: Mapped[str] = mapped_column(String(24), default="queued", index=True, nullable=False)
    progress_pct: Mapped[int] = mapped_column(
        Integer, default=0, server_default=text("0"), nullable=False
    )
    completed_steps: Mapped[int] = mapped_column(
        Integer, default=0, server_default=text("0"), nullable=False
    )
    total_steps: Mapped[int] = mapped_column(Integer, nullable=False)
    verification_run_id: Mapped[Optional[int]] = mapped_column(
        Integer, ForeignKey("verification_runs.id", ondelete="SET NULL"), nullable=True
    )
    error_message: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, nullable=False
    )
    started_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    completed_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, onupdate=utc_now, nullable=False
    )
