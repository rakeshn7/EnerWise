from datetime import datetime
from typing import Optional

from sqlalchemy import Boolean, DateTime, Float, ForeignKey, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.security import utc_now
from app.database.base import Base


class OptimizationRun(Base):
    __tablename__ = "optimization_runs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    building_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("buildings.id", ondelete="CASCADE"), index=True, nullable=False
    )
    requested_mode: Mapped[str] = mapped_column(String(16), nullable=False)
    actual_mode: Mapped[str] = mapped_column(String(32), nullable=False)
    fallback_triggered: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    fallback_reason: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    horizon_hours: Mapped[int] = mapped_column(Integer, default=6, nullable=False)
    solver_status: Mapped[str] = mapped_column(String(64), nullable=False)
    objective_value: Mapped[float] = mapped_column(Float, nullable=False)
    predicted_energy_kwh: Mapped[float] = mapped_column(Float, nullable=False)
    baseline_rbc_energy_kwh: Mapped[float] = mapped_column(Float, nullable=False)
    estimated_cost: Mapped[float] = mapped_column(Float, nullable=False)
    baseline_rbc_cost: Mapped[float] = mapped_column(Float, nullable=False)
    estimated_savings_kwh: Mapped[float] = mapped_column(Float, nullable=False)
    estimated_savings_cost: Mapped[float] = mapped_column(Float, nullable=False)
    estimated_co2_saved_kg: Mapped[float] = mapped_column(Float, nullable=False)
    recommended_setpoint_c: Mapped[float] = mapped_column(Float, nullable=False)
    explanation: Mapped[str] = mapped_column(Text, nullable=False)
    trajectory_json: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, index=True, nullable=False
    )

    building: Mapped["Building"] = relationship(back_populates="optimization_runs")


class HVACControlAction(Base):
    __tablename__ = "hvac_control_actions"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    building_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("buildings.id", ondelete="CASCADE"), index=True, nullable=False
    )
    optimization_run_id: Mapped[Optional[int]] = mapped_column(
        Integer, ForeignKey("optimization_runs.id", ondelete="SET NULL"), nullable=True
    )
    controller_type: Mapped[str] = mapped_column(String(32), nullable=False)
    current_setpoint_c: Mapped[float] = mapped_column(Float, nullable=False)
    recommended_setpoint_c: Mapped[float] = mapped_column(Float, nullable=False)
    applied_setpoint_c: Mapped[float] = mapped_column(Float, nullable=False)
    hvac_mode: Mapped[str] = mapped_column(String(32), nullable=False)
    ventilation_pct: Mapped[float] = mapped_column(Float, nullable=False)
    predicted_demand_kw: Mapped[float] = mapped_column(Float, nullable=False)
    estimated_cost: Mapped[float] = mapped_column(Float, nullable=False)
    comfort_constraint_ok: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    ventilation_constraint_ok: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    equipment_constraint_ok: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    safety_status: Mapped[str] = mapped_column(String(32), default="PASSED", nullable=False)
    reason: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, index=True, nullable=False
    )

    building: Mapped["Building"] = relationship(back_populates="control_actions")


class SystemAlert(Base):
    __tablename__ = "system_alerts"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    building_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("buildings.id", ondelete="CASCADE"), index=True, nullable=False
    )
    severity: Mapped[str] = mapped_column(String(16), nullable=False)  # info | warning | critical
    category: Mapped[str] = mapped_column(String(32), nullable=False)
    title: Mapped[str] = mapped_column(String(180), nullable=False)
    message: Mapped[str] = mapped_column(Text, nullable=False)
    is_resolved: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    resolved_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, index=True, nullable=False
    )

    building: Mapped["Building"] = relationship(back_populates="alerts")


class SimulationSession(Base):
    __tablename__ = "simulation_sessions"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    building_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("buildings.id", ondelete="CASCADE"), index=True, nullable=False
    )
    status: Mapped[str] = mapped_column(String(16), default="stopped", nullable=False)
    speed_multiplier: Mapped[float] = mapped_column(Float, default=1.0, nullable=False)
    seed: Mapped[int] = mapped_column(Integer, default=42, nullable=False)
    current_sim_time: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, nullable=False
    )
    current_indoor_temp_c: Mapped[float] = mapped_column(Float, default=22.5, nullable=False)
    current_setpoint_c: Mapped[float] = mapped_column(Float, default=22.5, nullable=False)
    step_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    started_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    stopped_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, onupdate=utc_now, nullable=False
    )

    building: Mapped["Building"] = relationship(back_populates="simulation_sessions")
