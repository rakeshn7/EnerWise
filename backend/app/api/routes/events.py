from typing import List

from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import authorize_building_access, get_current_user
from app.database.session import get_db
from app.models.advanced import BuildingEvent
from app.models.user import User
from app.schemas.advanced import (
    BuildingEventCreate,
    BuildingEventResponse,
    BuildingEventUpdate,
)
from app.services.events_service import (
    create_building_event,
    ensure_default_events_seeded,
    update_building_event,
)

router = APIRouter(prefix="/events", tags=["Events & Schedules"])


@router.get(
    "/{building_id}",
    response_model=List[BuildingEventResponse],
    summary="List simulated Airport flight schedules or Hotel PMS events for a building",
)
def list_building_events(
    building_id: int,
    request: Request,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    building = authorize_building_access(
        db, building_id, current_user, require_write=False, request=request
    )
    events = ensure_default_events_seeded(db, building)
    rows = db.scalars(
        select(BuildingEvent)
        .where(BuildingEvent.building_id == building.id)
        .order_by(BuildingEvent.estimated_time)
    ).all()
    return [BuildingEventResponse.model_validate(r) for r in (rows or events)]


@router.post(
    "/{building_id}",
    response_model=BuildingEventResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Add a simulated Airport flight event or Hotel PMS event",
)
def add_building_event(
    building_id: int,
    payload: BuildingEventCreate,
    request: Request,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    building = authorize_building_access(
        db, building_id, current_user, require_write=True, request=request
    )
    ev = create_building_event(db, building, payload.model_dump())
    return BuildingEventResponse.model_validate(ev)


@router.put(
    "/{event_id}",
    response_model=BuildingEventResponse,
    summary="Update a simulated Airport flight delay or Hotel PMS event",
)
def edit_building_event(
    event_id: int,
    payload: BuildingEventUpdate,
    request: Request,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    ev = db.get(BuildingEvent, event_id)
    if ev is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Event {event_id} not found.",
        )
    authorize_building_access(
        db, ev.building_id, current_user, require_write=True, request=request
    )
    updated = update_building_event(db, ev, payload.model_dump(exclude_unset=True))
    return BuildingEventResponse.model_validate(updated)


@router.delete(
    "/{event_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Delete a simulated event",
)
def delete_building_event(
    event_id: int,
    request: Request,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    ev = db.get(BuildingEvent, event_id)
    if ev is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Event {event_id} not found.",
        )
    authorize_building_access(
        db, ev.building_id, current_user, require_write=True, request=request
    )
    db.delete(ev)
    db.commit()
    return None
