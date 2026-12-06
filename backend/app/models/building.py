from datetime import datetime
from typing import List, Optional

from sqlalchemy import (
    Boolean,
    DateTime,
    Float,
    ForeignKey,
    Integer,
    String,
    UniqueConstraint,
    false,
    text,
    true,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.security import utc_now
from app.database.base import Base


class Building(Base):
    __tablename__ = "buildings"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    name: Mapped[str] = mapped_column(String(150), index=True, nullable=False)
    building_type: Mapped[str] = mapped_column(String(32), nullable=False)  # airport | hotel
    location: Mapped[str] = mapped_column(String(150), nullable=False)
    capacity: Mapped[int] = mapped_column(Integer, nullable=False)
    num_zones: Mapped[int] = mapped_column(Integer, default=4, nullable=False)
    floor_area_sqm: Mapped[float] = mapped_column(Float, default=25000.0, nullable=False)
    operating_start_hour: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    operating_end_hour: Mapped[int] = mapped_column(Integer, default=23, nullable=False)
    comfort_temp_min_c: Mapped[float] = mapped_column(Float, default=21.0, nullable=False)
    comfort_temp_max_c: Mapped[float] = mapped_column(Float, default=24.5, nullable=False)
    min_ventilation_pct: Mapped[float] = mapped_column(Float, default=30.0, nullable=False)
    hvac_capacity_kw: Mapped[float] = mapped_column(Float, default=800.0, nullable=False)
    hvac_cop: Mapped[float] = mapped_column(Float, default=3.4, nullable=False)
    thermal_resistance: Mapped[float] = mapped_column(Float, default=2.8, nullable=False)
    thermal_capacitance: Mapped[float] = mapped_column(Float, default=18.0, nullable=False)
    base_load_kw: Mapped[float] = mapped_column(Float, default=180.0, nullable=False)
    is_shared_demo: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default=false(), nullable=False
    )
    created_by: Mapped[Optional[int]] = mapped_column(
        Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, onupdate=utc_now, nullable=False
    )

    zones: Mapped[List["BuildingZone"]] = relationship(
        back_populates="building", cascade="all, delete-orphan"
    )
    settings: Mapped[Optional["BuildingSettings"]] = relationship(
        back_populates="building", uselist=False, cascade="all, delete-orphan"
    )
    tariffs: Mapped[List["ElectricityTariff"]] = relationship(
        back_populates="building", cascade="all, delete-orphan"
    )
    sensor_readings: Mapped[List["SensorReading"]] = relationship(
        back_populates="building", cascade="all, delete-orphan"
    )
    occupancy_records: Mapped[List["OccupancyRecord"]] = relationship(
        back_populates="building", cascade="all, delete-orphan"
    )
    weather_records: Mapped[List["WeatherRecord"]] = relationship(
        back_populates="building", cascade="all, delete-orphan"
    )
    forecasts: Mapped[List["EnergyForecast"]] = relationship(
        back_populates="building", cascade="all, delete-orphan"
    )
    control_actions: Mapped[List["HVACControlAction"]] = relationship(
        back_populates="building", cascade="all, delete-orphan"
    )
    optimization_runs: Mapped[List["OptimizationRun"]] = relationship(
        back_populates="building", cascade="all, delete-orphan"
    )
    energy_records: Mapped[List["EnergyConsumptionRecord"]] = relationship(
        back_populates="building", cascade="all, delete-orphan"
    )
    alerts: Mapped[List["SystemAlert"]] = relationship(
        back_populates="building", cascade="all, delete-orphan"
    )
    simulation_sessions: Mapped[List["SimulationSession"]] = relationship(
        back_populates="building", cascade="all, delete-orphan"
    )


class BuildingZone(Base):
    __tablename__ = "building_zones"
    __table_args__ = (
        UniqueConstraint("building_id", "zone_code", name="uq_building_zone_code"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    building_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("buildings.id", ondelete="CASCADE"), index=True, nullable=False
    )
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    zone_code: Mapped[str] = mapped_column(String(50), nullable=False)
    zone_type: Mapped[str] = mapped_column(String(50), nullable=False)
    capacity: Mapped[int] = mapped_column(Integer, nullable=False)
    floor_area_sqm: Mapped[float] = mapped_column(Float, nullable=False)
    target_temp_min_c: Mapped[float] = mapped_column(Float, nullable=False)
    target_temp_max_c: Mapped[float] = mapped_column(Float, nullable=False)
    min_ventilation_pct: Mapped[float] = mapped_column(Float, nullable=False)

    building: Mapped["Building"] = relationship(back_populates="zones")


class BuildingSettings(Base):
    __tablename__ = "building_settings"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    building_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("buildings.id", ondelete="CASCADE"),
        unique=True,
        index=True,
        nullable=False,
    )
    temp_min_c: Mapped[float] = mapped_column(Float, default=21.0, nullable=False)
    temp_max_c: Mapped[float] = mapped_column(Float, default=24.5, nullable=False)
    humidity_min_pct: Mapped[float] = mapped_column(Float, default=35.0, nullable=False)
    humidity_max_pct: Mapped[float] = mapped_column(Float, default=60.0, nullable=False)
    ventilation_min_pct: Mapped[float] = mapped_column(Float, default=30.0, nullable=False)
    hvac_min_setpoint_c: Mapped[float] = mapped_column(Float, default=18.0, nullable=False)
    hvac_max_setpoint_c: Mapped[float] = mapped_column(Float, default=27.0, nullable=False)
    hvac_max_power_kw: Mapped[float] = mapped_column(Float, default=800.0, nullable=False)
    electricity_tariff_per_kwh: Mapped[float] = mapped_column(Float, default=0.16, nullable=False)
    peak_tariff_per_kwh: Mapped[float] = mapped_column(Float, default=0.24, nullable=False)
    off_peak_tariff_per_kwh: Mapped[float] = mapped_column(Float, default=0.11, nullable=False)
    grid_emission_factor_kg_per_kwh: Mapped[float] = mapped_column(
        Float, default=0.42, nullable=False
    )
    active_controller_mode: Mapped[str] = mapped_column(String(16), default="MPC", nullable=False)
    mpc_horizon_hours: Mapped[int] = mapped_column(Integer, default=6, nullable=False)
    simulation_speed: Mapped[float] = mapped_column(Float, default=1.0, nullable=False)
    notify_comfort_breach: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    notify_high_demand: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    notify_safety_fallback: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    high_demand_threshold_kw: Mapped[float] = mapped_column(Float, default=700.0, nullable=False)
    preconditioning_enabled: Mapped[bool] = mapped_column(
        Boolean, default=True, server_default=true(), nullable=False
    )
    preconditioning_mode: Mapped[str] = mapped_column(
        String(24), default="automatic", server_default="automatic", nullable=False
    )
    require_human_approval: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default=false(), nullable=False
    )
    max_setpoint_step_c: Mapped[float] = mapped_column(
        Float, default=2.5, server_default=text("2.5"), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, onupdate=utc_now, nullable=False
    )

    building: Mapped["Building"] = relationship(back_populates="settings")
