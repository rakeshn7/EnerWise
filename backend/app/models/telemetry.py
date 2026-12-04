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

from app.database.base import Base


class SensorReading(Base):
    __tablename__ = "sensor_readings"
    __table_args__ = (
        UniqueConstraint(
            "building_id",
            "zone_key",
            "recorded_at",
            name="uq_sensor_reading_building_zone_time",
        ),
        Index("ix_sensor_readings_building_time", "building_id", "recorded_at"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    building_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("buildings.id", ondelete="CASCADE"), index=True, nullable=False
    )
    zone_id: Mapped[Optional[int]] = mapped_column(
        Integer, ForeignKey("building_zones.id", ondelete="SET NULL"), nullable=True
    )
    zone_key: Mapped[str] = mapped_column(String(64), default="building", nullable=False)
    recorded_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), index=True, nullable=False
    )
    indoor_temp_c: Mapped[float] = mapped_column(Float, nullable=False)
    outdoor_temp_c: Mapped[float] = mapped_column(Float, nullable=False)
    humidity_pct: Mapped[float] = mapped_column(Float, nullable=False)
    co2_ppm: Mapped[float] = mapped_column(Float, default=520.0, nullable=False)
    occupancy_count: Mapped[int] = mapped_column(Integer, nullable=False)
    hvac_setpoint_c: Mapped[float] = mapped_column(Float, nullable=False)
    hvac_status: Mapped[str] = mapped_column(String(32), nullable=False)
    hvac_power_kw: Mapped[float] = mapped_column(Float, nullable=False)
    total_power_kw: Mapped[float] = mapped_column(Float, nullable=False)
    tariff_per_kwh: Mapped[float] = mapped_column(Float, nullable=False)
    is_simulated: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)

    building: Mapped["Building"] = relationship(back_populates="sensor_readings")


class OccupancyRecord(Base):
    __tablename__ = "occupancy_records"
    __table_args__ = (
        Index("ix_occupancy_building_time", "building_id", "recorded_at"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    building_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("buildings.id", ondelete="CASCADE"), index=True, nullable=False
    )
    zone_id: Mapped[Optional[int]] = mapped_column(
        Integer, ForeignKey("building_zones.id", ondelete="SET NULL"), nullable=True
    )
    recorded_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), index=True, nullable=False
    )
    occupancy_count: Mapped[int] = mapped_column(Integer, nullable=False)
    occupancy_ratio: Mapped[float] = mapped_column(Float, nullable=False)
    event_type: Mapped[str] = mapped_column(String(64), default="baseline", nullable=False)
    event_label: Mapped[Optional[str]] = mapped_column(String(200), nullable=True)
    is_forecast: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    is_simulated: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)

    building: Mapped["Building"] = relationship(back_populates="occupancy_records")


class WeatherRecord(Base):
    __tablename__ = "weather_records"
    __table_args__ = (
        Index("ix_weather_building_time", "building_id", "recorded_at"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    building_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("buildings.id", ondelete="CASCADE"), index=True, nullable=False
    )
    recorded_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), index=True, nullable=False
    )
    outdoor_temp_c: Mapped[float] = mapped_column(Float, nullable=False)
    humidity_pct: Mapped[float] = mapped_column(Float, nullable=False)
    solar_irradiance_wm2: Mapped[float] = mapped_column(Float, default=250.0, nullable=False)
    wind_speed_ms: Mapped[float] = mapped_column(Float, default=3.0, nullable=False)
    is_forecast: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    is_simulated: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)

    building: Mapped["Building"] = relationship(back_populates="weather_records")
