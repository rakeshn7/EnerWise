import math
from datetime import datetime, timedelta, timezone
from typing import Dict, List, Optional, Tuple

import numpy as np

from app.core.security import ensure_utc
from app.models.building import Building, BuildingSettings
from app.services.calculations import select_tou_tariff
from app.simulation.interface import (
    BuildingSimulatorInterface,
    DisturbanceForecast,
    SimulationAction,
    SimulationObservation,
    SimulationStepResult,
)


def is_hour_operating(hour: int, start_hour: int, end_hour: int) -> bool:
    h = hour % 24
    if start_hour == 0 and end_hour == 23:
        return True
    if start_hour <= end_hour:
        return start_hour <= h <= end_hour
    return h >= start_hour or h <= end_hour


def compute_weather_at(
    timestamp: datetime,
    building_type: str,
    rng: Optional[np.random.Generator] = None,
) -> Tuple[float, float]:
    """Deterministic seasonal + diurnal weather curve with optional bounded noise."""
    ts = ensure_utc(timestamp)
    hour = ts.hour + ts.minute / 60.0
    day_of_year = ts.timetuple().tm_yday
    seasonal_offset = 3.0 * math.sin(2 * math.pi * (day_of_year - 80) / 365.0)
    base_mean = 25.5 if building_type == "airport" else 26.5
    diurnal = 5.8 * math.sin(2 * math.pi * (hour - 9.0) / 24.0)
    noise = float(rng.normal(0.0, 0.35)) if rng is not None else 0.0
    outdoor_temp_c = round(base_mean + seasonal_offset + diurnal + noise, 2)

    humidity = 56.0 - 9.5 * math.sin(2 * math.pi * (hour - 9.0) / 24.0)
    if rng is not None:
        humidity += float(rng.normal(0.0, 1.5))
    humidity_pct = round(max(28.0, min(85.0, humidity)), 1)
    return outdoor_temp_c, humidity_pct


def compute_occupancy_and_event(
    timestamp: datetime,
    building: Building,
    rng: Optional[np.random.Generator] = None,
) -> Tuple[int, str, Optional[str]]:
    """Generate realistic Airport flight-wave or Hotel schedule occupancy."""
    ts = ensure_utc(timestamp)
    hour = ts.hour + ts.minute / 60.0
    is_weekend = ts.weekday() >= 5
    cap = max(1, int(building.capacity))

    if building.building_type == "airport":
        # Three distinct flight arrival & departure waves
        wave_morning = 0.55 * math.exp(-((hour - 7.5) ** 2) / 3.2)
        wave_midday = 0.48 * math.exp(-((hour - 13.0) ** 2) / 3.5)
        wave_evening = 0.62 * math.exp(-((hour - 19.2) ** 2) / 4.0)
        base_ratio = 0.16 if (5 <= hour <= 23) else 0.08
        ratio = base_ratio + wave_morning + wave_midday + wave_evening
        if is_weekend:
            ratio *= 1.06

        if 5.5 <= hour <= 9.5:
            event_type = "flight_departure"
            event_label = "Morning Departure Wave (Terminals A & B)"
        elif 11.5 <= hour <= 15.0:
            event_type = "flight_arrival"
            event_label = "Midday International Arrival Bank"
        elif 17.0 <= hour <= 21.5:
            event_type = "flight_arrival"
            event_label = "Evening Peak Arrival & Transfer Wave"
        else:
            event_type = "baseline"
            event_label = "Standard Terminal Transit Operations"
    else:
        # Hotel: overnight guest peak, morning breakfast/checkout, daytime conference, afternoon check-in
        overnight = 0.68 if (hour >= 21.0 or hour <= 7.0) else 0.28
        checkout_breakfast = 0.24 * math.exp(-((hour - 8.5) ** 2) / 2.2)
        conference = (0.32 if not is_weekend else 0.15) * math.exp(
            -((hour - 13.5) ** 2) / 5.5
        )
        checkin = 0.36 * math.exp(-((hour - 16.8) ** 2) / 3.8)
        ratio = min(0.96, overnight + checkout_breakfast + conference + checkin)

        if 7.0 <= hour <= 10.5:
            event_type = "hotel_checkout"
            event_label = "Morning Breakfast & Guest Checkout Window"
        elif 10.5 < hour <= 15.5:
            event_type = "conference_event"
            event_label = "Midday Conference & Banquet Hall Occupancy"
        elif 15.5 < hour <= 20.5:
            event_type = "hotel_checkin"
            event_label = "Afternoon Guest Check-in & Dining Peak"
        else:
            event_type = "baseline"
            event_label = "Overnight Guest Room Occupancy"

    noise_factor = 1.0 + (float(rng.normal(0.0, 0.035)) if rng is not None else 0.0)
    count = int(round(max(0.0, min(1.05, ratio * noise_factor)) * cap))
    return count, event_type, event_label


def simulate_thermal_step(
    indoor_temp_c: float,
    outdoor_temp_c: float,
    setpoint_c: float,
    ventilation_pct: float,
    occupancy_count: int,
    building: Building,
    settings: BuildingSettings,
    is_operating: bool,
    dt_hours: float = 1.0,
    round_outputs: bool = True,
) -> Tuple[float, float, float, float, str]:
    """
    Shared RC building thermal dynamics step used consistently by Simulator & MPC.

    Returns:
        (next_indoor_temp_c, hvac_power_kw, non_hvac_power_kw, total_power_kw, hvac_status)
    """
    cap = max(1, int(building.capacity))
    occ_ratio = max(0.0, min(1.2, occupancy_count / cap))
    vent_pct = max(float(settings.ventilation_min_pct), min(100.0, float(ventilation_pct)))
    max_hvac_kw = min(float(building.hvac_capacity_kw), float(settings.hvac_max_power_kw))
    cop = max(1.5, float(building.hvac_cop))
    r_th = max(0.5, float(building.thermal_resistance))
    c_th = max(2.0, float(building.thermal_capacitance))

    # Non-HVAC baseline load (lighting, escalators/elevators, IT, kitchen/baggage)
    if is_operating:
        non_hvac_kw = float(building.base_load_kw) * (0.48 + 0.52 * occ_ratio)
    else:
        non_hvac_kw = float(building.base_load_kw) * 0.34

    # Ventilation baseline power (fan power scales moderately with damper percentage)
    vent_power_kw = max_hvac_kw * 0.06 * (vent_pct / 100.0)

    # Thermal heat gains (°C equivalent push before dividing by capacitance)
    q_env = (outdoor_temp_c - indoor_temp_c) / r_th
    q_occ = 2.1 * occ_ratio + (0.35 if is_operating else 0.05)

    # Free-floating indoor temperature drift without active cooling/heating
    drift_rate = (q_env + q_occ) / (c_th * 0.32)
    projected_free_temp = indoor_temp_c + drift_rate * dt_hours

    # Required thermal shift to track setpoint cleanly
    temp_error_cool = projected_free_temp - setpoint_c
    temp_error_heat = setpoint_c - projected_free_temp

    if temp_error_cool > 0.0:
        # Cooling mode: electrical power proportional to thermal heat extracted / COP
        desired_drop = min(temp_error_cool, 4.5)
        thermal_kw_needed = desired_drop * c_th * 22.0
        cooling_elec_kw = min(max_hvac_kw - vent_power_kw, thermal_kw_needed / cop)
        cooling_elec_kw = max(0.0, cooling_elec_kw)
        actual_drop = (cooling_elec_kw * cop) / (c_th * 22.0)
        next_temp = projected_free_temp - actual_drop
        hvac_power_kw = vent_power_kw + cooling_elec_kw
        hvac_status = "cooling"
    elif temp_error_heat > 0.45:
        # Heating mode when building is colder than setpoint
        desired_rise = min((temp_error_heat - 0.45) * 0.75, 3.0)
        thermal_kw_needed = desired_rise * c_th * 18.0
        heating_elec_kw = min((max_hvac_kw - vent_power_kw) * 0.7, thermal_kw_needed / (cop * 0.9))
        heating_elec_kw = max(0.0, heating_elec_kw)
        actual_rise = (heating_elec_kw * cop * 0.9) / (c_th * 18.0)
        next_temp = projected_free_temp + actual_rise
        hvac_power_kw = vent_power_kw + heating_elec_kw
        hvac_status = "heating"
    else:
        next_temp = projected_free_temp
        hvac_power_kw = vent_power_kw
        hvac_status = "eco_standby"

    next_temp = max(12.0, min(40.0, next_temp))
    hvac_power_kw = max(0.0, min(max_hvac_kw, hvac_power_kw))
    non_hvac_kw = max(0.0, non_hvac_kw)
    total_power_kw = hvac_power_kw + non_hvac_kw
    if round_outputs:
        return (
            round(next_temp, 2),
            round(hvac_power_kw, 2),
            round(non_hvac_kw, 2),
            round(total_power_kw, 2),
            hvac_status,
        )
    return next_temp, hvac_power_kw, non_hvac_kw, total_power_kw, hvac_status


class ThermalRCBuildingSimulator(BuildingSimulatorInterface):
    """Configurable RC thermal + occupancy simulator for Airport & Hotel environments."""

    def __init__(self, building: Building, settings: BuildingSettings) -> None:
        self.building = building
        self.settings = settings
        self._seed = 42
        self._rng = np.random.default_rng(self._seed)
        self._current_time = datetime.now(timezone.utc).replace(
            minute=0, second=0, microsecond=0
        )
        self._indoor_temp_c = round(
            (settings.temp_min_c + settings.temp_max_c) / 2.0, 2
        )
        self._step_index = 0

    def reset(
        self,
        seed: int,
        start_time: datetime,
        initial_indoor_temp_c: Optional[float] = None,
    ) -> SimulationObservation:
        self._seed = int(seed)
        self._rng = np.random.default_rng(self._seed)
        self._current_time = ensure_utc(start_time)
        self._step_index = 0
        if initial_indoor_temp_c is not None:
            self._indoor_temp_c = float(initial_indoor_temp_c)
        else:
            self._indoor_temp_c = round(
                (self.settings.temp_min_c + self.settings.temp_max_c) / 2.0, 2
            )

        outdoor_temp_c, humidity_pct = compute_weather_at(
            self._current_time, self.building.building_type, None
        )
        occ, _, _ = compute_occupancy_and_event(
            self._current_time, self.building, None
        )
        tariff, _ = select_tou_tariff(
            self._current_time.hour,
            self.settings.electricity_tariff_per_kwh,
            self.settings.peak_tariff_per_kwh,
            self.settings.off_peak_tariff_per_kwh,
        )
        is_op = is_hour_operating(
            self._current_time.hour,
            self.building.operating_start_hour,
            self.building.operating_end_hour,
        )
        co2_ppm = round(420.0 + 480.0 * (occ / max(1, self.building.capacity)), 1)
        return SimulationObservation(
            recorded_at=self._current_time,
            indoor_temp_c=self._indoor_temp_c,
            outdoor_temp_c=outdoor_temp_c,
            humidity_pct=humidity_pct,
            co2_ppm=co2_ppm,
            occupancy_count=occ,
            hvac_setpoint_c=round(
                (self.settings.temp_min_c + self.settings.temp_max_c) / 2.0, 2
            ),
            hvac_status="eco_standby",
            hvac_power_kw=round(self.building.hvac_capacity_kw * 0.08, 2),
            non_hvac_power_kw=round(self.building.base_load_kw * 0.65, 2),
            total_power_kw=round(
                self.building.hvac_capacity_kw * 0.08 + self.building.base_load_kw * 0.65,
                2,
            ),
            tariff_per_kwh=tariff,
            is_operating=is_op,
        )

    def step(
        self, action: SimulationAction, dt_minutes: int = 60
    ) -> SimulationStepResult:
        self._step_index += 1
        self._current_time = self._current_time + timedelta(minutes=dt_minutes)
        dt_hours = dt_minutes / 60.0

        step_rng = np.random.default_rng(self._seed + self._step_index * 7919)
        outdoor_temp_c, humidity_pct = compute_weather_at(
            self._current_time, self.building.building_type, step_rng
        )
        occupancy_count, event_type, event_label = compute_occupancy_and_event(
            self._current_time, self.building, step_rng
        )
        is_op = is_hour_operating(
            self._current_time.hour,
            self.building.operating_start_hour,
            self.building.operating_end_hour,
        )
        tariff, _ = select_tou_tariff(
            self._current_time.hour,
            self.settings.electricity_tariff_per_kwh,
            self.settings.peak_tariff_per_kwh,
            self.settings.off_peak_tariff_per_kwh,
        )

        safe_sp = max(
            self.settings.hvac_min_setpoint_c,
            min(self.settings.hvac_max_setpoint_c, float(action.setpoint_c)),
        )
        safe_vent = max(
            self.settings.ventilation_min_pct,
            min(100.0, float(action.ventilation_pct)),
        )

        next_temp, hvac_kw, non_hvac_kw, total_kw, hvac_status = simulate_thermal_step(
            indoor_temp_c=self._indoor_temp_c,
            outdoor_temp_c=outdoor_temp_c,
            setpoint_c=safe_sp,
            ventilation_pct=safe_vent,
            occupancy_count=occupancy_count,
            building=self.building,
            settings=self.settings,
            is_operating=is_op,
            dt_hours=dt_hours,
        )
        self._indoor_temp_c = next_temp

        occ_ratio = occupancy_count / max(1, self.building.capacity)
        co2_ppm = round(
            415.0 + 520.0 * occ_ratio * (100.0 / max(safe_vent, 25.0)) * 0.45, 1
        )

        zone_readings = self._build_zone_breakdown(
            next_temp, occupancy_count, safe_vent, hvac_kw
        )

        obs = SimulationObservation(
            recorded_at=self._current_time,
            indoor_temp_c=next_temp,
            outdoor_temp_c=outdoor_temp_c,
            humidity_pct=humidity_pct,
            co2_ppm=co2_ppm,
            occupancy_count=occupancy_count,
            hvac_setpoint_c=round(safe_sp, 2),
            hvac_status=hvac_status,
            hvac_power_kw=hvac_kw,
            non_hvac_power_kw=non_hvac_kw,
            total_power_kw=total_kw,
            tariff_per_kwh=tariff,
            is_operating=is_op,
        )
        return SimulationStepResult(
            observation=obs,
            event_type=event_type,
            event_label=event_label,
            zone_readings=zone_readings,
        )

    def _build_zone_breakdown(
        self,
        building_temp_c: float,
        total_occupancy: int,
        ventilation_pct: float,
        hvac_kw: float,
    ) -> List[Dict[str, object]]:
        zones = list(getattr(self.building, "zones", []) or [])
        if not zones:
            default_names = (
                ["Terminal Concourse", "Security Checkpoint", "Boarding Gates", "Baggage Claim"]
                if self.building.building_type == "airport"
                else ["Guest Rooms", "Main Lobby", "Restaurant", "Conference Hall"]
            )
            return [
                {
                    "zone_code": f"Z{idx+1}",
                    "zone_name": name,
                    "indoor_temp_c": round(building_temp_c + (idx - 1.5) * 0.2, 2),
                    "occupancy_count": int(round(total_occupancy / len(default_names))),
                    "ventilation_pct": round(ventilation_pct, 1),
                    "hvac_power_kw": round(hvac_kw / len(default_names), 2),
                }
                for idx, name in enumerate(default_names)
            ]

        total_cap = sum(max(1, z.capacity) for z in zones)
        breakdown: List[Dict[str, object]] = []
        for idx, z in enumerate(zones):
            weight = max(1, z.capacity) / total_cap
            offset = ((idx % 3) - 1) * 0.25
            breakdown.append(
                {
                    "zone_id": z.id,
                    "zone_code": z.zone_code,
                    "zone_name": z.name,
                    "zone_type": z.zone_type,
                    "indoor_temp_c": round(building_temp_c + offset, 2),
                    "occupancy_count": int(round(total_occupancy * weight)),
                    "capacity": z.capacity,
                    "ventilation_pct": round(max(z.min_ventilation_pct, ventilation_pct), 1),
                    "hvac_power_kw": round(hvac_kw * weight, 2),
                }
            )
        return breakdown

    def get_profile_metadata(self) -> Dict[str, object]:
        return {
            "building_type": self.building.building_type,
            "profile_name": (
                "Airport Terminal Dynamics Profile"
                if self.building.building_type == "airport"
                else "Commercial Hotel Hospitality Profile"
            ),
            "adapter_type": "ThermalRCBuildingSimulator",
            "supported_future_adapters": ["EnergyPlus", "Sinergym", "CityLearn"],
            "seed": self._seed,
        }

    def predict_disturbances(
        self, start_time: datetime, horizon_hours: int
    ) -> List[DisturbanceForecast]:
        base = ensure_utc(start_time)
        forecasts: List[DisturbanceForecast] = []
        for step_hr in range(horizon_hours):
            ts = base + timedelta(hours=step_hr + 1)
            outdoor_temp_c, humidity_pct = compute_weather_at(
                ts, self.building.building_type, None
            )
            occ, _, _ = compute_occupancy_and_event(ts, self.building, None)
            tariff, _ = select_tou_tariff(
                ts.hour,
                self.settings.electricity_tariff_per_kwh,
                self.settings.peak_tariff_per_kwh,
                self.settings.off_peak_tariff_per_kwh,
            )
            is_op = is_hour_operating(
                ts.hour,
                self.building.operating_start_hour,
                self.building.operating_end_hour,
            )
            forecasts.append(
                DisturbanceForecast(
                    step_hour=step_hr,
                    timestamp=ts.isoformat(),
                    outdoor_temp_c=outdoor_temp_c,
                    humidity_pct=humidity_pct,
                    occupancy_count=occ,
                    tariff_per_kwh=tariff,
                    is_operating=is_op,
                )
            )
        return forecasts
