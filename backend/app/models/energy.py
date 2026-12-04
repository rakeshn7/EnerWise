from datetime import datetime
from typing import Optional

from sqlalchemy import (
    Boolean,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.security import utc_now
from app.database.base import Base


class ElectricityTariff(Base):
    __tablename__ = "electricity_tariffs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    building_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("buildings.id", ondelete="CASCADE"), index=True, nullable=False
    )
    name: Mapped[str] = mapped_column(String(100), nullable=False)
    period_type: Mapped[str] = mapped_column(String(32), nullable=False)  # off_peak | mid_peak | on_peak
    start_hour: Mapped[int] = mapped_column(Integer, nullable=False)
    end_hour: Mapped[int] = mapped_column(Integer, nullable=False)
    rate_per_kwh: Mapped[float] = mapped_column(Float, nullable=False)
    currency: Mapped[str] = mapped_column(String(8), default="USD", nullable=False)
    effective_from: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, nullable=False
    )

    building: Mapped["Building"] = relationship(back_populates="tariffs")


class EnergyForecast(Base):
    __tablename__ = "energy_forecasts"
    __table_args__ = (
        Index(
            "ix_forecast_building_batch",
            "building_id",
            "run_batch_id",
            "target_timestamp",
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    building_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("buildings.id", ondelete="CASCADE"), index=True, nullable=False
    )
    run_batch_id: Mapped[str] = mapped_column(String(64), index=True, nullable=False)
    horizon_hours: Mapped[int] = mapped_column(Integer, nullable=False)
    model_name: Mapped[str] = mapped_column(String(64), nullable=False)
    generated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, index=True, nullable=False
    )
    target_timestamp: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), index=True, nullable=False
    )
    predicted_kw: Mapped[float] = mapped_column(Float, nullable=False)
    lower_bound_kw: Mapped[float] = mapped_column(Float, nullable=False)
    upper_bound_kw: Mapped[float] = mapped_column(Float, nullable=False)
    actual_kw: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    predicted_outdoor_temp_c: Mapped[float] = mapped_column(Float, nullable=False)
    predicted_occupancy: Mapped[int] = mapped_column(Integer, nullable=False)
    tariff_per_kwh: Mapped[float] = mapped_column(Float, nullable=False)
    mae_kw: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    rmse_kw: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    mape_pct: Mapped[Optional[float]] = mapped_column(Float, nullable=True)

    building: Mapped["Building"] = relationship(back_populates="forecasts")


class EnergyConsumptionRecord(Base):
    __tablename__ = "energy_consumption_records"
    __table_args__ = (
        UniqueConstraint("building_id", "recorded_at", name="uq_energy_record_building_time"),
        Index("ix_energy_building_time", "building_id", "recorded_at"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    building_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("buildings.id", ondelete="CASCADE"), index=True, nullable=False
    )
    recorded_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), index=True, nullable=False
    )
    interval_minutes: Mapped[int] = mapped_column(Integer, default=60, nullable=False)
    power_kw: Mapped[float] = mapped_column(Float, nullable=False)
    energy_kwh: Mapped[float] = mapped_column(Float, nullable=False)
    hvac_power_kw: Mapped[float] = mapped_column(Float, nullable=False)
    non_hvac_power_kw: Mapped[float] = mapped_column(Float, nullable=False)
    tariff_per_kwh: Mapped[float] = mapped_column(Float, nullable=False)
    energy_cost: Mapped[float] = mapped_column(Float, nullable=False)
    grid_emission_factor: Mapped[float] = mapped_column(Float, nullable=False)
    co2_emissions_kg: Mapped[float] = mapped_column(Float, nullable=False)
    controller_mode: Mapped[str] = mapped_column(String(16), default="MPC", nullable=False)
    baseline_rbc_energy_kwh: Mapped[float] = mapped_column(Float, nullable=False)
    baseline_rbc_cost: Mapped[float] = mapped_column(Float, nullable=False)
    baseline_rbc_co2_kg: Mapped[float] = mapped_column(Float, nullable=False)
    is_simulated: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)

    building: Mapped["Building"] = relationship(back_populates="energy_records")
