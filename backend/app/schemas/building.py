from typing import List, Literal, Optional
from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.schemas.common import UTCDatetime


BuildingType = Literal["airport", "hotel"]
ControllerMode = Literal["RBC", "MPC", "RL", "HYBRID"]
PreconditioningMode = Literal["automatic", "manual_approval", "disabled"]


class BuildingZoneSchema(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    building_id: int
    name: str
    zone_code: str
    zone_type: str
    capacity: int
    floor_area_sqm: float
    target_temp_min_c: float
    target_temp_max_c: float
    min_ventilation_pct: float


class BuildingBase(BaseModel):
    name: str = Field(min_length=2, max_length=150)
    building_type: BuildingType
    location: str = Field(min_length=2, max_length=150)
    capacity: int = Field(gt=0, le=500000)
    num_zones: int = Field(ge=1, le=64, default=4)
    floor_area_sqm: float = Field(gt=50.0, le=2000000.0, default=25000.0)
    operating_start_hour: int = Field(ge=0, le=23, default=0)
    operating_end_hour: int = Field(ge=0, le=23, default=23)
    comfort_temp_min_c: float = Field(ge=15.0, le=26.0, default=21.0)
    comfort_temp_max_c: float = Field(ge=18.0, le=30.0, default=24.5)
    min_ventilation_pct: float = Field(ge=10.0, le=100.0, default=30.0)
    hvac_capacity_kw: float = Field(gt=10.0, le=50000.0, default=800.0)
    hvac_cop: float = Field(ge=1.5, le=7.0, default=3.4)
    thermal_resistance: float = Field(ge=0.5, le=10.0, default=2.8)
    thermal_capacitance: float = Field(ge=2.0, le=100.0, default=18.0)
    base_load_kw: float = Field(ge=5.0, le=25000.0, default=180.0)

    @model_validator(mode="after")
    def validate_comfort_range(self) -> "BuildingBase":
        if self.comfort_temp_min_c >= self.comfort_temp_max_c:
            raise ValueError("comfort_temp_min_c must be less than comfort_temp_max_c")
        return self


class BuildingCreate(BuildingBase):
    pass


class BuildingUpdate(BaseModel):
    name: Optional[str] = Field(default=None, min_length=2, max_length=150)
    building_type: Optional[BuildingType] = None
    location: Optional[str] = Field(default=None, min_length=2, max_length=150)
    capacity: Optional[int] = Field(default=None, gt=0, le=500000)
    num_zones: Optional[int] = Field(default=None, ge=1, le=64)
    floor_area_sqm: Optional[float] = Field(default=None, gt=50.0, le=2000000.0)
    operating_start_hour: Optional[int] = Field(default=None, ge=0, le=23)
    operating_end_hour: Optional[int] = Field(default=None, ge=0, le=23)
    comfort_temp_min_c: Optional[float] = Field(default=None, ge=15.0, le=26.0)
    comfort_temp_max_c: Optional[float] = Field(default=None, ge=18.0, le=30.0)
    min_ventilation_pct: Optional[float] = Field(default=None, ge=10.0, le=100.0)
    hvac_capacity_kw: Optional[float] = Field(default=None, gt=10.0, le=50000.0)
    hvac_cop: Optional[float] = Field(default=None, ge=1.5, le=7.0)
    thermal_resistance: Optional[float] = Field(default=None, ge=0.5, le=10.0)
    thermal_capacitance: Optional[float] = Field(default=None, ge=2.0, le=100.0)
    base_load_kw: Optional[float] = Field(default=None, ge=5.0, le=25000.0)


class BuildingResponse(BuildingBase):
    model_config = ConfigDict(from_attributes=True)

    id: int
    created_by: Optional[int] = None
    created_at: UTCDatetime
    updated_at: UTCDatetime
    zones: List[BuildingZoneSchema] = []


class BuildingSettingsResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    building_id: int
    temp_min_c: float
    temp_max_c: float
    humidity_min_pct: float
    humidity_max_pct: float
    ventilation_min_pct: float
    hvac_min_setpoint_c: float
    hvac_max_setpoint_c: float
    hvac_max_power_kw: float
    electricity_tariff_per_kwh: float
    peak_tariff_per_kwh: float
    off_peak_tariff_per_kwh: float
    grid_emission_factor_kg_per_kwh: float
    active_controller_mode: str
    mpc_horizon_hours: int
    simulation_speed: float
    notify_comfort_breach: bool
    notify_high_demand: bool
    notify_safety_fallback: bool
    high_demand_threshold_kw: float
    preconditioning_enabled: bool = True
    preconditioning_mode: str = "automatic"
    require_human_approval: bool = False
    max_setpoint_step_c: float = 2.5
    updated_at: UTCDatetime


class BuildingSettingsUpdate(BaseModel):
    temp_min_c: Optional[float] = Field(default=None, ge=15.0, le=26.0)
    temp_max_c: Optional[float] = Field(default=None, ge=18.0, le=30.0)
    humidity_min_pct: Optional[float] = Field(default=None, ge=15.0, le=65.0)
    humidity_max_pct: Optional[float] = Field(default=None, ge=35.0, le=90.0)
    ventilation_min_pct: Optional[float] = Field(default=None, ge=10.0, le=100.0)
    hvac_min_setpoint_c: Optional[float] = Field(default=None, ge=14.0, le=24.0)
    hvac_max_setpoint_c: Optional[float] = Field(default=None, ge=20.0, le=32.0)
    hvac_max_power_kw: Optional[float] = Field(default=None, gt=10.0, le=50000.0)
    electricity_tariff_per_kwh: Optional[float] = Field(default=None, gt=0.0, le=5.0)
    peak_tariff_per_kwh: Optional[float] = Field(default=None, gt=0.0, le=5.0)
    off_peak_tariff_per_kwh: Optional[float] = Field(default=None, gt=0.0, le=5.0)
    grid_emission_factor_kg_per_kwh: Optional[float] = Field(default=None, gt=0.0, le=3.0)
    active_controller_mode: Optional[ControllerMode] = None
    mpc_horizon_hours: Optional[int] = Field(default=None, ge=1, le=24)
    simulation_speed: Optional[float] = Field(default=None, ge=0.25, le=60.0)
    notify_comfort_breach: Optional[bool] = None
    notify_high_demand: Optional[bool] = None
    notify_safety_fallback: Optional[bool] = None
    high_demand_threshold_kw: Optional[float] = Field(default=None, gt=10.0, le=50000.0)
    preconditioning_enabled: Optional[bool] = None
    preconditioning_mode: Optional[PreconditioningMode] = None
    require_human_approval: Optional[bool] = None
    max_setpoint_step_c: Optional[float] = Field(default=None, ge=0.5, le=6.0)
