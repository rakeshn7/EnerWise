import math
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional, Sequence, Tuple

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


@dataclass
class _ZoneSpec:
    zone_id: Optional[int]
    zone_code: str
    zone_name: str
    zone_type: str
    capacity: int
    floor_area_sqm: float
    target_temp_min_c: float
    target_temp_max_c: float
    min_ventilation_pct: float


_DEFAULT_AIRPORT_ZONE_TPLS = [
    ("Main Terminal Concourse", "T1-CONC", "terminal_concourse", 1600, 18000.0, 21.0, 24.5, 35.0),
    ("Security Screening Hall", "T1-SEC", "security_checkpoint", 900, 8500.0, 20.5, 23.5, 45.0),
    ("Departure Gates A1-A18", "T1-GATE", "boarding_gates", 1100, 14500.0, 21.0, 24.5, 35.0),
    ("Baggage Claim & Customs", "T1-BAG", "baggage_claim", 600, 7000.0, 21.5, 25.0, 30.0),
]

_DEFAULT_HOTEL_ZONE_TPLS = [
    ("Guest Rooms Wing", "HT-ROOM", "guest_rooms", 420, 10500.0, 21.0, 24.0, 30.0),
    ("Grand Atrium Lobby", "HT-LOBBY", "lobby", 160, 2800.0, 21.0, 24.5, 35.0),
    ("All-Day Dining Restaurant", "HT-REST", "restaurant", 140, 2200.0, 20.5, 23.5, 45.0),
    ("Executive Conference Center", "HT-CONF", "conference_rooms", 130, 3000.0, 21.0, 24.0, 40.0),
]


def resolve_building_zone_specs(
    building: Building, settings: BuildingSettings
) -> List[_ZoneSpec]:
    """Return configured BuildingZone specs or realistic scaled defaults."""
    db_zones = sorted(
        list(getattr(building, "zones", []) or []),
        key=lambda z: (getattr(z, "id", 0) or 0, getattr(z, "zone_code", "")),
    )
    if db_zones:
        return [
            _ZoneSpec(
                zone_id=getattr(z, "id", None),
                zone_code=z.zone_code,
                zone_name=z.name,
                zone_type=z.zone_type,
                capacity=max(1, int(z.capacity)),
                floor_area_sqm=max(10.0, float(z.floor_area_sqm)),
                target_temp_min_c=float(z.target_temp_min_c),
                target_temp_max_c=float(z.target_temp_max_c),
                min_ventilation_pct=float(z.min_ventilation_pct),
            )
            for z in db_zones
        ]

    templates = (
        _DEFAULT_AIRPORT_ZONE_TPLS
        if building.building_type == "airport"
        else _DEFAULT_HOTEL_ZONE_TPLS
    )
    count = max(1, int(getattr(building, "num_zones", 4) or 4))
    selected = [templates[idx % len(templates)] for idx in range(count)]
    tpl_cap_total = max(1, sum(int(t[3]) for t in selected))
    tpl_area_total = max(1.0, sum(float(t[4]) for t in selected))
    caps = [
        max(1, int(round(building.capacity * (int(t[3]) / tpl_cap_total))))
        for t in selected
    ]
    if building.capacity >= count:
        caps[0] = max(1, caps[0] + (int(building.capacity) - sum(caps)))
    areas = [
        round(building.floor_area_sqm * (float(t[4]) / tpl_area_total), 1)
        for t in selected
    ]
    if areas:
        areas[0] = round(max(10.0, areas[0] + (float(building.floor_area_sqm) - sum(areas))), 1)

    return [
        _ZoneSpec(
            zone_id=None,
            zone_code=f"{tpl[1]}-{idx + 1}" if idx >= len(templates) else tpl[1],
            zone_name=f"{tpl[0]}-{idx + 1}" if idx >= len(templates) else tpl[0],
            zone_type=tpl[2],
            capacity=caps[idx],
            floor_area_sqm=areas[idx],
            target_temp_min_c=max(float(settings.temp_min_c) - 0.5, float(tpl[5])),
            target_temp_max_c=min(float(settings.temp_max_c) + 0.5, float(tpl[6])),
            min_ventilation_pct=max(15.0, float(tpl[7])),
        )
        for idx, tpl in enumerate(selected)
    ]


def compute_zone_occupancy(
    spec: _ZoneSpec,
    timestamp: datetime,
    building: Building,
    events: Optional[Sequence[Any]] = None,
    rng: Optional[np.random.Generator] = None,
) -> int:
    """Compute realistic operational occupancy for an individual building zone."""
    ts = ensure_utc(timestamp)
    hour = ts.hour + ts.minute / 60.0
    is_weekend = ts.weekday() >= 5
    z_type = spec.zone_type

    if building.building_type == "airport":
        if z_type == "security_checkpoint":
            # Screening queues surge ~45-60 min ahead of departure waves
            wave = (
                0.56 * math.exp(-((hour - 6.5) ** 2) / 2.0)
                + 0.46 * math.exp(-((hour - 12.1) ** 2) / 2.2)
                + 0.58 * math.exp(-((hour - 18.1) ** 2) / 2.4)
            )
            base = 0.14 if (5 <= hour <= 23) else 0.04
            ripple = 0.04 * math.sin(2.0 * math.pi * (hour - 5.5) / 4.0)
            ratio = base + wave + ripple
        elif z_type == "boarding_gates":
            # Departure holdrooms peak right around boarding/departure banks
            wave = (
                0.52 * math.exp(-((hour - 7.5) ** 2) / 2.2)
                + 0.44 * math.exp(-((hour - 13.2) ** 2) / 2.4)
                + 0.54 * math.exp(-((hour - 19.2) ** 2) / 2.6)
            )
            base = 0.11 if (5 <= hour <= 23) else 0.04
            ratio = base + wave
        elif z_type == "baggage_claim":
            # Arrival reclaim peaks during/after landing waves
            wave = (
                0.48 * math.exp(-((hour - 8.6) ** 2) / 2.0)
                + 0.42 * math.exp(-((hour - 14.1) ** 2) / 2.2)
                + 0.52 * math.exp(-((hour - 20.2) ** 2) / 2.3)
            )
            base = 0.08 if (5 <= hour <= 23) else 0.03
            ratio = base + wave
        else:
            # Main Terminal Concourse: continuous dwell & multi-wave passenger transit
            wave = (
                0.42 * math.exp(-((hour - 7.3) ** 2) / 3.8)
                + 0.36 * math.exp(-((hour - 13.0) ** 2) / 4.2)
                + 0.46 * math.exp(-((hour - 19.1) ** 2) / 4.8)
            )
            base = 0.22 if (5 <= hour <= 23) else 0.09
            ripple = 0.035 * math.sin(2.0 * math.pi * (hour - 6.0) / 12.0)
            ratio = base + wave + ripple

        if is_weekend:
            ratio *= 1.06
    else:
        if z_type == "guest_rooms":
            ratio = (0.74 if (hour >= 21.0 or hour <= 7.5) else 0.24) + 0.08 * math.exp(
                -((hour - 18.5) ** 2) / 3.0
            )
        elif z_type == "lobby":
            ratio = (
                (0.16 if 6.0 <= hour <= 22.0 else 0.06)
                + 0.42 * math.exp(-((hour - 8.5) ** 2) / 2.2)
                + 0.48 * math.exp(-((hour - 16.5) ** 2) / 3.5)
            )
        elif z_type == "restaurant":
            ratio = (
                0.04
                + 0.52 * math.exp(-((hour - 8.2) ** 2) / 1.8)
                + 0.38 * math.exp(-((hour - 12.8) ** 2) / 1.8)
                + 0.60 * math.exp(-((hour - 19.8) ** 2) / 2.2)
            )
        else:
            # Conference & executive rooms
            wk_scale = 0.22 if is_weekend else 1.0
            ratio = 0.04 + wk_scale * (
                0.56 * math.exp(-((hour - 10.5) ** 2) / 2.6)
                + 0.52 * math.exp(-((hour - 14.5) ** 2) / 2.8)
            )

    event_boost = 0.0
    for ev in events or []:
        ev_time_raw = getattr(ev, "estimated_time", None) or getattr(ev, "scheduled_time", None)
        if ev_time_raw is None:
            continue
        ev_time = ensure_utc(ev_time_raw)
        pax = float(getattr(ev, "expected_occupants", 0) or 0)
        if pax <= 0:
            continue
        dt_hours = (ts - ev_time).total_seconds() / 3600.0
        ev_zone = getattr(ev, "zone_code", None)
        ev_dir = getattr(ev, "direction", None)

        if ev_zone and ev_zone == spec.zone_code:
            if abs(dt_hours) <= 1.25:
                event_boost += pax * max(0.0, 1.0 - abs(dt_hours) / 1.5)
        elif building.building_type == "airport":
            if ev_dir == "departure":
                if z_type == "security_checkpoint":
                    # Queue surge ~45 min prior to departure
                    q_diff = abs(dt_hours + 0.75)
                    if q_diff <= 1.15:
                        event_boost += pax * 0.55 * max(0.0, 1.0 - q_diff / 1.35)
                elif z_type == "boarding_gates":
                    # Gate holdroom fills ~18 min prior through departure
                    g_diff = abs(dt_hours + 0.30)
                    if g_diff <= 1.05:
                        event_boost += pax * 0.75 * max(0.0, 1.0 - g_diff / 1.25)
                elif z_type == "terminal_concourse":
                    c_diff = abs(dt_hours + 0.85)
                    if c_diff <= 1.35:
                        event_boost += pax * 0.30 * max(0.0, 1.0 - c_diff / 1.55)
            elif ev_dir == "arrival":
                if z_type == "baggage_claim":
                    # Baggage claim peaks ~24 min after arrival landing
                    b_diff = abs(dt_hours - 0.40)
                    if b_diff <= 1.15:
                        event_boost += pax * 0.85 * max(0.0, 1.0 - b_diff / 1.35)
                elif z_type == "terminal_concourse":
                    c_diff = abs(dt_hours - 0.25)
                    if c_diff <= 1.25:
                        event_boost += pax * 0.30 * max(0.0, 1.0 - c_diff / 1.45)

    noise_factor = 1.0 + (float(rng.normal(0.0, 0.02)) if rng is not None else 0.0)
    raw_occ = max(0.0, ratio * noise_factor * spec.capacity + event_boost)
    return int(round(min(spec.capacity * 1.05, raw_occ)))


def _reconcile_integer_sum(raw_values: List[int], target_sum: int, max_caps: List[int]) -> List[int]:
    """Scale integer zone counts smoothly to match target_sum while preserving differentiation."""
    if not raw_values:
        return []
    target = max(0, int(target_sum))
    current_sum = sum(raw_values)
    if current_sum <= 0:
        cap_total = max(1, sum(max_caps))
        floats = [target * (c / cap_total) for c in max_caps]
    else:
        floats = [v * (target / current_sum) for v in raw_values]
    floors = [int(math.floor(x)) for x in floats]
    rem = target - sum(floors)
    order = sorted(range(len(floats)), key=lambda idx: floats[idx] - floors[idx], reverse=True)
    for idx in order[: max(0, rem)]:
        floors[idx] += 1
    if rem < 0:
        neg_order = sorted(range(len(floats)), key=lambda idx: floats[idx] - floors[idx])
        for idx in neg_order[: abs(rem)]:
            if floors[idx] > 0:
                floors[idx] -= 1
    return floors


_ZONE_DCV_GAIN: Dict[str, float] = {
    "security_checkpoint": 46.0,
    "boarding_gates": 40.0,
    "baggage_claim": 38.0,
    "terminal_concourse": 32.0,
    "conference_rooms": 42.0,
    "restaurant": 38.0,
    "lobby": 30.0,
    "guest_rooms": 22.0,
}


def simulate_zones_step(
    *,
    timestamp: datetime,
    outdoor_temp_c: float,
    setpoint_c: float,
    building_ventilation_pct: float,
    building: Building,
    settings: BuildingSettings,
    is_operating: bool,
    dt_hours: float = 1.0,
    prev_zone_temps: Optional[Dict[str, float]] = None,
    fallback_indoor_temp_c: Optional[float] = None,
    events: Optional[Sequence[Any]] = None,
    rng: Optional[np.random.Generator] = None,
    target_occupancy_count: Optional[int] = None,
    target_hvac_kw: Optional[float] = None,
    target_indoor_temp_c: Optional[float] = None,
) -> Tuple[List[Dict[str, object]], float, float, float, float, int]:
    """
    Simulate zone-level occupancy, ventilation, indoor temperatures, and HVAC loads
    and aggregate building-level metrics from individual zone physics.
    """
    specs = resolve_building_zone_specs(building, settings)
    total_area = max(1.0, sum(s.floor_area_sqm for s in specs))
    max_hvac_kw = min(float(building.hvac_capacity_kw), float(settings.hvac_max_power_kw))
    cop = max(1.5, float(building.hvac_cop))
    r_th = max(0.5, float(building.thermal_resistance))
    c_th = max(2.0, float(building.thermal_capacitance))
    bldg_mid = 0.5 * (float(settings.temp_min_c) + float(settings.temp_max_c))
    default_temp = (
        float(fallback_indoor_temp_c)
        if fallback_indoor_temp_c is not None
        else round(bldg_mid, 2)
    )

    raw_occupancies = [
        compute_zone_occupancy(spec, timestamp, building, events=events, rng=rng)
        for spec in specs
    ]
    if target_occupancy_count is not None:
        zone_occupancies = _reconcile_integer_sum(
            raw_occupancies, target_occupancy_count, [s.capacity for s in specs]
        )
    else:
        zone_occupancies = raw_occupancies

    zone_temps: List[float] = []
    zone_vents: List[float] = []
    zone_hvac_kws: List[float] = []
    zone_non_hvac_kws: List[float] = []
    area_shares = [s.floor_area_sqm / total_area for s in specs]

    for idx, spec in enumerate(specs):
        share = area_shares[idx]
        occ_z = zone_occupancies[idx]
        occ_ratio = max(0.0, min(1.2, occ_z / max(1, spec.capacity)))
        z_mid = 0.5 * (spec.target_temp_min_c + spec.target_temp_max_c)

        # Zone-specific demand-controlled ventilation respecting zone safe floor and type
        zone_safe_min = max(float(settings.ventilation_min_pct), float(spec.min_ventilation_pct))
        dcv_gain = _ZONE_DCV_GAIN.get(spec.zone_type, 34.0)
        dcv_target = zone_safe_min + dcv_gain * min(1.1, occ_ratio)
        z_vent = round(
            max(
                zone_safe_min,
                min(100.0, 0.25 * float(building_ventilation_pct) + 0.75 * dcv_target),
            ),
            1,
        )
        zone_vents.append(z_vent)

        z_prev_temp = (
            float(prev_zone_temps[spec.zone_code])
            if prev_zone_temps and spec.zone_code in prev_zone_temps
            else default_temp + (z_mid - bldg_mid) * 0.4
        )
        # Finite proportional VAV/AHU tracking + internal passenger thermal residual
        # reflects higher cooling load & slight temperature rise during zone occupancy surges
        thermal_inertia_offset = 0.42 * (occ_ratio - 0.35) + (
            0.12 if spec.zone_type in {"terminal_concourse", "boarding_gates", "lobby"} else -0.05
        ) * max(0.0, (outdoor_temp_c - 22.0) / 10.0)
        z_sp = max(
            float(settings.hvac_min_setpoint_c),
            min(
                float(settings.hvac_max_setpoint_c),
                float(setpoint_c) + (z_mid - bldg_mid) * 0.45 + thermal_inertia_offset,
            ),
        )

        # Scaled zone RC physics
        z_max_hvac = max(0.5, max_hvac_kw * share)
        z_non_hvac = max(
            0.0,
            (float(building.base_load_kw) * share)
            * ((0.48 + 0.52 * occ_ratio) if is_operating else 0.34),
        )
        z_vent_power = z_max_hvac * 0.06 * (z_vent / 100.0)
        z_c_th = c_th * share

        q_env = (outdoor_temp_c - z_prev_temp) / r_th
        q_occ = 2.1 * occ_ratio + (0.35 if is_operating else 0.05)
        drift_rate = (q_env + q_occ) / (c_th * 0.32)
        projected_free = z_prev_temp + drift_rate * dt_hours

        err_cool = projected_free - z_sp
        err_heat = z_sp - projected_free
        if err_cool > 0.0:
            desired_drop = min(err_cool, 4.5)
            thermal_kw_needed = desired_drop * z_c_th * 22.0
            cool_elec = max(0.0, min(z_max_hvac - z_vent_power, thermal_kw_needed / cop))
            actual_drop = (cool_elec * cop) / max(1e-6, z_c_th * 22.0)
            z_next_temp = projected_free - actual_drop
            z_hvac_kw = z_vent_power + cool_elec
        elif err_heat > 0.45:
            desired_rise = min((err_heat - 0.45) * 0.75, 3.0)
            thermal_kw_needed = desired_rise * z_c_th * 18.0
            heat_elec = max(0.0, min((z_max_hvac - z_vent_power) * 0.7, thermal_kw_needed / (cop * 0.9)))
            actual_rise = (heat_elec * cop * 0.9) / max(1e-6, z_c_th * 18.0)
            z_next_temp = projected_free + actual_rise
            z_hvac_kw = z_vent_power + heat_elec
        else:
            z_next_temp = projected_free
            z_hvac_kw = z_vent_power

        z_next_temp = max(12.0, min(40.0, z_next_temp))
        z_hvac_kw = max(0.0, min(z_max_hvac, z_hvac_kw))

        zone_temps.append(z_next_temp)
        zone_hvac_kws.append(z_hvac_kw)
        zone_non_hvac_kws.append(z_non_hvac)

    # Reconcile legacy stored SensorReading snapshots if explicit targets are supplied
    if target_hvac_kw is not None:
        raw_hvac_sum = sum(zone_hvac_kws)
        if raw_hvac_sum > 1e-6:
            scale = float(target_hvac_kw) / raw_hvac_sum
            zone_hvac_kws = [v * scale for v in zone_hvac_kws]
        else:
            zone_hvac_kws = [float(target_hvac_kw) * s for s in area_shares]

    if target_indoor_temp_c is not None and zone_temps:
        raw_mean_temp = sum(t * s for t, s in zip(zone_temps, area_shares))
        shift = float(target_indoor_temp_c) - raw_mean_temp
        zone_temps = [max(12.0, min(40.0, t + shift)) for t in zone_temps]

    zone_readings: List[Dict[str, object]] = []
    for idx, spec in enumerate(specs):
        row: Dict[str, object] = {
            "zone_code": spec.zone_code,
            "zone_name": spec.zone_name,
            "zone_type": spec.zone_type,
            "indoor_temp_c": round(zone_temps[idx], 2),
            "occupancy_count": int(zone_occupancies[idx]),
            "capacity": spec.capacity,
            "ventilation_pct": zone_vents[idx],
            "hvac_power_kw": round(zone_hvac_kws[idx], 2),
        }
        if spec.zone_id is not None:
            row["zone_id"] = spec.zone_id
        zone_readings.append(row)

    agg_hvac_kw = round(sum(zone_hvac_kws), 2)
    if target_hvac_kw is not None and zone_readings:
        rounded_sum = sum(float(r["hvac_power_kw"]) for r in zone_readings)
        diff = round(float(target_hvac_kw) - rounded_sum, 2)
        if abs(diff) >= 0.01:
            top_idx = max(range(len(zone_readings)), key=lambda i: float(zone_readings[i]["hvac_power_kw"]))
            adjusted = max(0.0, round(float(zone_readings[top_idx]["hvac_power_kw"]) + diff, 2))
            zone_readings[top_idx]["hvac_power_kw"] = adjusted
            agg_hvac_kw = round(sum(float(r["hvac_power_kw"]) for r in zone_readings), 2)

    agg_occ = int(sum(zone_occupancies))
    agg_hvac_kw = round(sum(float(r["hvac_power_kw"]) for r in zone_readings), 2)
    agg_non_hvac_kw = round(sum(zone_non_hvac_kws), 2)
    agg_total_kw = round(agg_hvac_kw + agg_non_hvac_kw, 2)
    agg_temp = round(sum(t * s for t, s in zip(zone_temps, area_shares)), 2)

    return zone_readings, agg_temp, agg_hvac_kw, agg_non_hvac_kw, agg_total_kw, agg_occ


def compute_zone_weighted_ventilation(
    zone_readings: Sequence[Dict[str, object]],
    building: Building,
    settings: BuildingSettings,
) -> float:
    """Compute area-weighted building ventilation percentage from zone readings."""
    if not zone_readings:
        return round(max(0.0, min(100.0, float(settings.ventilation_min_pct))), 1)

    specs = resolve_building_zone_specs(building, settings)
    area_by_code = {s.zone_code: max(1.0, float(s.floor_area_sqm)) for s in specs}

    weighted_sum = 0.0
    total_weight = 0.0
    for reading in zone_readings:
        vent = float(reading.get("ventilation_pct", settings.ventilation_min_pct))  # type: ignore[arg-type]
        code = str(reading.get("zone_code", ""))
        weight = area_by_code.get(code, float(reading.get("floor_area_sqm", 1.0) or 1.0))  # type: ignore[arg-type]
        weighted_sum += vent * weight
        total_weight += weight

    if total_weight <= 0.0:
        return round(max(0.0, min(100.0, float(settings.ventilation_min_pct))), 1)

    agg_vent = weighted_sum / total_weight
    return round(max(float(settings.ventilation_min_pct), min(100.0, agg_vent)), 1)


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
        self._zone_temps: Dict[str, float] = {}

    def warm_zone_states(
        self,
        reference_time: datetime,
        setpoint_c: float,
        ventilation_pct: float,
        events: Optional[Sequence[Any]] = None,
    ) -> None:
        """Seed per-zone temperatures smoothly around current indoor temperature before stepping."""
        ref_ts = ensure_utc(reference_time)
        out_t, _ = compute_weather_at(ref_ts, self.building.building_type, None)
        is_op = is_hour_operating(
            ref_ts.hour,
            self.building.operating_start_hour,
            self.building.operating_end_hour,
        )
        zone_rows, *_ = simulate_zones_step(
            timestamp=ref_ts,
            outdoor_temp_c=out_t,
            setpoint_c=setpoint_c,
            building_ventilation_pct=ventilation_pct,
            building=self.building,
            settings=self.settings,
            is_operating=is_op,
            dt_hours=1.0,
            fallback_indoor_temp_c=self._indoor_temp_c,
            events=events,
            target_indoor_temp_c=self._indoor_temp_c,
        )
        self._zone_temps = {
            str(r["zone_code"]): float(r["indoor_temp_c"]) for r in zone_rows
        }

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
        self._zone_temps = {}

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
        self,
        action: SimulationAction,
        dt_minutes: int = 60,
        events: Optional[Sequence[Any]] = None,
    ) -> SimulationStepResult:
        self._step_index += 1
        self._current_time = self._current_time + timedelta(minutes=dt_minutes)
        dt_hours = dt_minutes / 60.0

        step_rng = np.random.default_rng(self._seed + self._step_index * 7919)
        outdoor_temp_c, humidity_pct = compute_weather_at(
            self._current_time, self.building.building_type, step_rng
        )
        _, event_type, event_label = compute_occupancy_and_event(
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

        prev_indoor = self._indoor_temp_c
        zone_readings, next_temp, hvac_kw, non_hvac_kw, total_kw, occupancy_count = (
            simulate_zones_step(
                timestamp=self._current_time,
                outdoor_temp_c=outdoor_temp_c,
                setpoint_c=safe_sp,
                building_ventilation_pct=safe_vent,
                building=self.building,
                settings=self.settings,
                is_operating=is_op,
                dt_hours=dt_hours,
                prev_zone_temps=self._zone_temps or None,
                fallback_indoor_temp_c=prev_indoor,
                events=events,
                rng=step_rng,
            )
        )
        self._zone_temps = {
            str(r["zone_code"]): float(r["indoor_temp_c"]) for r in zone_readings
        }
        self._indoor_temp_c = next_temp

        _, _, _, _, hvac_status = simulate_thermal_step(
            indoor_temp_c=prev_indoor,
            outdoor_temp_c=outdoor_temp_c,
            setpoint_c=safe_sp,
            ventilation_pct=safe_vent,
            occupancy_count=occupancy_count,
            building=self.building,
            settings=self.settings,
            is_operating=is_op,
            dt_hours=dt_hours,
        )

        occ_ratio = occupancy_count / max(1, self.building.capacity)
        co2_ppm = round(
            415.0 + 520.0 * occ_ratio * (100.0 / max(safe_vent, 25.0)) * 0.45, 1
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
        *,
        timestamp: Optional[datetime] = None,
        outdoor_temp_c: Optional[float] = None,
        setpoint_c: Optional[float] = None,
        events: Optional[Sequence[Any]] = None,
    ) -> List[Dict[str, object]]:
        ts = ensure_utc(timestamp) if timestamp is not None else self._current_time
        out_t = (
            float(outdoor_temp_c)
            if outdoor_temp_c is not None
            else compute_weather_at(ts, self.building.building_type, None)[0]
        )
        sp = (
            float(setpoint_c)
            if setpoint_c is not None
            else round((self.settings.temp_min_c + self.settings.temp_max_c) / 2.0, 2)
        )
        is_op = is_hour_operating(
            ts.hour,
            self.building.operating_start_hour,
            self.building.operating_end_hour,
        )
        zone_rows, *_ = simulate_zones_step(
            timestamp=ts,
            outdoor_temp_c=out_t,
            setpoint_c=sp,
            building_ventilation_pct=ventilation_pct,
            building=self.building,
            settings=self.settings,
            is_operating=is_op,
            dt_hours=1.0,
            fallback_indoor_temp_c=building_temp_c,
            events=events,
            target_occupancy_count=total_occupancy,
            target_hvac_kw=hvac_kw,
            target_indoor_temp_c=building_temp_c,
        )
        return zone_rows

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
