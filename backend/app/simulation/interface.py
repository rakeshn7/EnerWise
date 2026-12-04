from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from datetime import datetime
from typing import Dict, List, Optional


@dataclass(frozen=True)
class SimulationAction:
    setpoint_c: float
    ventilation_pct: float


@dataclass
class SimulationObservation:
    recorded_at: datetime
    indoor_temp_c: float
    outdoor_temp_c: float
    humidity_pct: float
    co2_ppm: float
    occupancy_count: int
    hvac_setpoint_c: float
    hvac_status: str
    hvac_power_kw: float
    non_hvac_power_kw: float
    total_power_kw: float
    tariff_per_kwh: float
    is_operating: bool


@dataclass
class DisturbanceForecast:
    step_hour: int
    timestamp: str
    outdoor_temp_c: float
    humidity_pct: float
    occupancy_count: int
    tariff_per_kwh: float
    is_operating: bool


@dataclass
class SimulationStepResult:
    observation: SimulationObservation
    event_type: str
    event_label: Optional[str]
    zone_readings: List[Dict[str, object]] = field(default_factory=list)


class BuildingSimulatorInterface(ABC):
    """Abstract building simulator contract compatible with future EnergyPlus, Sinergym, and CityLearn adapters."""

    @abstractmethod
    def reset(
        self,
        seed: int,
        start_time: datetime,
        initial_indoor_temp_c: Optional[float] = None,
    ) -> SimulationObservation:
        """Reset simulation state reproducibly at start_time."""

    @abstractmethod
    def step(
        self, action: SimulationAction, dt_minutes: int = 60
    ) -> SimulationStepResult:
        """Advance building state by dt_minutes under the supplied HVAC action."""

    @abstractmethod
    def get_profile_metadata(self) -> Dict[str, object]:
        """Return metadata describing the building environment profile."""

    @abstractmethod
    def predict_disturbances(
        self, start_time: datetime, horizon_hours: int
    ) -> List[DisturbanceForecast]:
        """Return hourly weather, occupancy, and tariff disturbances for MPC and forecasting."""
