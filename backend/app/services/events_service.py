from datetime import datetime, timedelta
from typing import Any, Dict, List

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.security import ensure_utc, utc_now
from app.models.advanced import BuildingEvent
from app.models.building import Building, BuildingSettings
from app.services.calculations import select_tou_tariff
from app.simulation.engine import (
    compute_occupancy_and_event,
    compute_weather_at,
    is_hour_operating,
)
from app.simulation.interface import DisturbanceForecast


def ensure_default_events_seeded(db: Session, building: Building) -> List[BuildingEvent]:
    """Seed realistic simulated Airport flight bank or Hotel PMS events if none exist."""
    existing = list(
        db.scalars(
            select(BuildingEvent)
            .where(BuildingEvent.building_id == building.id)
            .order_by(BuildingEvent.estimated_time)
        ).all()
    )
    if existing:
        return existing

    anchor = utc_now().replace(minute=0, second=0, microsecond=0)
    items: List[BuildingEvent] = []
    if building.building_type == "airport":
        flight_specs = [
            ("EW-204", "arrival", "Terminal 1", "T1-BAG", 2, 340, 15, "Widebody International Arrival"),
            ("EW-418", "departure", "Terminal 1", "T1-SEC", 4, 520, 0, "Afternoon Hub Departure Bank"),
            ("EW-709", "arrival", "Terminal 1", "T1-CONC", 5, 680, 20, "Evening International Arrival Wave"),
            ("EW-882", "departure", "Terminal 1", "T1-GATE", 7, 460, 0, "Late Evening Long-Haul Departures"),
        ]
        for fnum, direction, terminal, zone_code, offset_hr, pax, delay_min, title in flight_specs:
            sched = anchor + timedelta(hours=offset_hr)
            est = sched + timedelta(minutes=delay_min)
            items.append(
                BuildingEvent(
                    building_id=building.id,
                    event_category="flight",
                    title=f"{fnum} {title}",
                    flight_number=fnum,
                    direction=direction,
                    terminal=terminal,
                    delay_minutes=delay_min,
                    zone_code=zone_code,
                    scheduled_time=sched,
                    estimated_time=est,
                    expected_occupants=pax,
                    notes="Simulated airport flight wave for surge pre-conditioning.",
                    is_simulated=True,
                )
            )
    else:
        pms_specs = [
            ("checkin_wave", "Afternoon VIP & Group Check-in Surge", "HT-LOBBY", 3, 210, 78.0),
            ("conference", "Enterprise Leadership Symposium", "HT-CONF", 5, 190, 86.0),
            ("restaurant_peak", "Evening Banquet & Dining Peak", "HT-REST", 6, 175, 88.0),
            ("checkout_wave", "Morning Express Checkout Rush", "HT-LOBBY", 15, 220, 62.0),
        ]
        for pms_type, title, zone_code, offset_hr, guests, occ_pct in pms_specs:
            sched = anchor + timedelta(hours=offset_hr)
            items.append(
                BuildingEvent(
                    building_id=building.id,
                    event_category="hotel_pms",
                    title=title,
                    pms_event_type=pms_type,
                    room_occupancy_pct=occ_pct,
                    zone_code=zone_code,
                    scheduled_time=sched,
                    estimated_time=sched,
                    expected_occupants=guests,
                    notes="Simulated Hotel PMS event (not a live PMS integration).",
                    is_simulated=True,
                )
            )

    db.add_all(items)
    db.commit()
    for it in items:
        db.refresh(it)
    return items


def create_building_event(
    db: Session, building: Building, payload: Dict[str, Any]
) -> BuildingEvent:
    sched = ensure_utc(payload["scheduled_time"])
    delay = int(payload.get("delay_minutes") or 0)
    est = sched + timedelta(minutes=delay)
    ev = BuildingEvent(
        building_id=building.id,
        event_category=payload["event_category"],
        title=payload["title"].strip(),
        flight_number=payload.get("flight_number"),
        direction=payload.get("direction"),
        terminal=payload.get("terminal"),
        delay_minutes=delay,
        pms_event_type=payload.get("pms_event_type"),
        room_occupancy_pct=payload.get("room_occupancy_pct"),
        zone_code=payload.get("zone_code"),
        scheduled_time=sched,
        estimated_time=est,
        expected_occupants=int(payload["expected_occupants"]),
        notes=payload.get("notes"),
        is_simulated=True,
    )
    db.add(ev)
    db.commit()
    db.refresh(ev)
    return ev


def update_building_event(
    db: Session, ev: BuildingEvent, updates: Dict[str, Any]
) -> BuildingEvent:
    for key, val in updates.items():
        if key == "scheduled_time" and val is not None:
            setattr(ev, key, ensure_utc(val))
        else:
            setattr(ev, key, val)
    ev.estimated_time = ensure_utc(ev.scheduled_time) + timedelta(
        minutes=int(ev.delay_minutes or 0)
    )
    db.commit()
    db.refresh(ev)
    return ev


def compute_event_aware_disturbances(
    db: Session,
    building: Building,
    settings: BuildingSettings,
    start_time: datetime,
    horizon_hours: int,
) -> List[DisturbanceForecast]:
    """Combine baseline diurnal occupancy, weather, tariffs, and scheduled Flight/PMS surges."""
    base = ensure_utc(start_time)
    window_end = base + timedelta(hours=horizon_hours + 2)
    events = list(
        db.scalars(
            select(BuildingEvent).where(
                BuildingEvent.building_id == building.id,
                BuildingEvent.estimated_time >= base - timedelta(hours=1),
                BuildingEvent.estimated_time <= window_end,
            )
        ).all()
    )

    cap = max(1, int(building.capacity))
    forecasts: List[DisturbanceForecast] = []

    for step_hr in range(horizon_hours):
        ts = base + timedelta(hours=step_hr + 1)
        outdoor_temp_c, humidity_pct = compute_weather_at(
            ts, building.building_type, None
        )
        base_occ, _, _ = compute_occupancy_and_event(ts, building, None)

        # Add overlapping flight / PMS surge contributions within +/- 75 minutes of estimated_time
        event_boost = 0
        for ev in events:
            est = ensure_utc(ev.estimated_time)
            diff_hours = abs((ts - est).total_seconds()) / 3600.0
            if diff_hours <= 1.25:
                weight = max(0.0, 1.0 - diff_hours / 1.5)
                event_boost += int(round(ev.expected_occupants * weight))

        combined_occ = min(int(round(cap * 1.05)), base_occ + event_boost)
        tariff, _ = select_tou_tariff(
            ts.hour,
            settings.electricity_tariff_per_kwh,
            settings.peak_tariff_per_kwh,
            settings.off_peak_tariff_per_kwh,
        )
        is_op = is_hour_operating(
            ts.hour, building.operating_start_hour, building.operating_end_hour
        )
        forecasts.append(
            DisturbanceForecast(
                step_hour=step_hr,
                timestamp=ts.isoformat(),
                outdoor_temp_c=outdoor_temp_c,
                humidity_pct=humidity_pct,
                occupancy_count=combined_occ,
                tariff_per_kwh=tariff,
                is_operating=is_op,
            )
        )

    return forecasts
