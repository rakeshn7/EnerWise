from typing import List, Optional

from fastapi import APIRouter, Depends, Query, Request
from sqlalchemy import desc, select
from sqlalchemy.orm import Session

from app.api.deps import (
    authorize_building_access,
    get_building_settings_or_create,
    get_current_user,
)
from app.database.session import get_db
from app.models.advanced import BuildingEvent
from app.models.operations import HVACControlAction
from app.models.telemetry import OccupancyRecord, SensorReading
from app.models.user import User
from app.schemas.operations import (
    MonitoringCurrentResponse,
    OccupancyEventResponse,
    SensorReadingResponse,
)
from app.services.simulation_service import (
    advance_simulation_steps,
    get_or_create_simulation_session,
)
from app.simulation.engine import ThermalRCBuildingSimulator

router = APIRouter(prefix="/monitoring", tags=["Monitoring"])


@router.get(
    "/current/{building_id}",
    response_model=MonitoringCurrentResponse,
    summary="Get current live or simulated sensor state for a building",
)
def get_current_monitoring(
    building_id: int,
    request: Request,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    building = authorize_building_access(
        db,
        building_id,
        current_user,
        require_write=False,
        with_zones=True,
        request=request,
    )
    settings = get_building_settings_or_create(db, building)
    session = get_or_create_simulation_session(db, building, settings)

    latest = db.scalar(
        select(SensorReading)
        .where(SensorReading.building_id == building.id, SensorReading.zone_key == "building")
        .order_by(desc(SensorReading.recorded_at))
        .limit(1)
    )
    if latest is None:
        session, created = advance_simulation_steps(
            db, building, settings, steps=1, speed_multiplier=settings.simulation_speed
        )
        latest = created[-1]

    latest_occ = db.scalar(
        select(OccupancyRecord)
        .where(OccupancyRecord.building_id == building.id)
        .order_by(desc(OccupancyRecord.recorded_at))
        .limit(1)
    )
    latest_action = db.scalar(
        select(HVACControlAction)
        .where(HVACControlAction.building_id == building.id)
        .order_by(desc(HVACControlAction.created_at))
        .limit(1)
    )
    events = list(
        db.scalars(
            select(BuildingEvent)
            .where(BuildingEvent.building_id == building.id)
            .order_by(BuildingEvent.estimated_time)
        ).all()
    )

    sim = ThermalRCBuildingSimulator(building, settings)
    zone_breakdown = sim._build_zone_breakdown(
        latest.indoor_temp_c,
        latest.occupancy_count,
        latest_action.ventilation_pct if latest_action else settings.ventilation_min_pct,
        latest.hvac_power_kw,
        timestamp=latest.recorded_at,
        outdoor_temp_c=latest.outdoor_temp_c,
        setpoint_c=latest.hvac_setpoint_c,
        events=events,
    )

    return MonitoringCurrentResponse(
        building_id=building.id,
        building_name=building.name,
        building_type=building.building_type,
        data_source_label=(
            "Simulated Telemetry (No physical BMS sensors connected)"
            if latest.is_simulated
            else "Live Hardware Telemetry"
        ),
        is_simulated=latest.is_simulated,
        simulation_status=session.status,
        current_reading=SensorReadingResponse.model_validate(latest),
        latest_event_label=latest_occ.event_label if latest_occ else None,
        comfort_temp_min_c=settings.temp_min_c,
        comfort_temp_max_c=settings.temp_max_c,
        safety_status=latest_action.safety_status if latest_action else "PASSED",
        active_controller_mode=settings.active_controller_mode,
        zone_breakdown=zone_breakdown,
    )


@router.get(
    "/history/{building_id}",
    response_model=List[SensorReadingResponse],
    summary="Get historical sensor readings for a building",
)
def get_monitoring_history(
    building_id: int,
    request: Request,
    hours: int = Query(default=48, ge=1, le=720),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    authorize_building_access(
        db, building_id, current_user, require_write=False, request=request
    )
    rows = db.scalars(
        select(SensorReading)
        .where(SensorReading.building_id == building_id, SensorReading.zone_key == "building")
        .order_by(desc(SensorReading.recorded_at))
        .limit(hours)
    ).all()
    return [SensorReadingResponse.model_validate(r) for r in reversed(rows)]


@router.get(
    "/occupancy/{building_id}",
    response_model=dict,
    summary="Get historical and upcoming scheduled occupancy events",
)
def get_occupancy_and_events(
    building_id: int,
    request: Request,
    hours: int = Query(default=24, ge=1, le=168),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    building = authorize_building_access(
        db, building_id, current_user, require_write=False, request=request
    )
    settings = get_building_settings_or_create(db, building)

    past = db.scalars(
        select(OccupancyRecord)
        .where(OccupancyRecord.building_id == building_id)
        .order_by(desc(OccupancyRecord.recorded_at))
        .limit(hours)
    ).all()
    past_items = [OccupancyEventResponse.model_validate(p) for p in reversed(past)]

    sim = ThermalRCBuildingSimulator(building, settings)
    anchor = past_items[-1].recorded_at if past_items else None
    from app.core.security import utc_now
    from app.services.events_service import (
        compute_event_aware_disturbances,
        ensure_default_events_seeded,
    )
    from app.simulation.engine import compute_occupancy_and_event

    ensure_default_events_seeded(db, building)
    start = anchor or utc_now().replace(minute=0, second=0, microsecond=0)
    disturbances = compute_event_aware_disturbances(db, building, settings, start, 12)
    upcoming = []
    for d in disturbances:
        from datetime import datetime as _dt

        ts = _dt.fromisoformat(d.timestamp)
        _, ev_type, ev_label = compute_occupancy_and_event(ts, building, None)
        upcoming.append(
            {
                "recorded_at": ts.isoformat(),
                "occupancy_count": d.occupancy_count,
                "occupancy_ratio": round(d.occupancy_count / max(1, building.capacity), 3),
                "event_type": ev_type,
                "event_label": ev_label,
                "is_forecast": True,
                "is_simulated": True,
            }
        )

    return {
        "building_id": building.id,
        "building_type": building.building_type,
        "capacity": building.capacity,
        "historical_events": [item.model_dump(mode="json") for item in past_items],
        "upcoming_occupancy": upcoming,
    }
