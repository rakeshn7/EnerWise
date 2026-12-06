from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy.orm import Session

from app.api.deps import (
    authorize_building_access,
    get_building_settings_or_create,
    get_current_user,
)
from app.core.rate_limit import expensive_op_limiter
from app.core.security import utc_now
from app.database.session import get_db
from app.models.user import User
from app.schemas.operations import (
    SensorReadingResponse,
    SimulationStartRequest,
    SimulationStatusResponse,
    SimulationStopRequest,
)
from app.services.simulation_service import (
    advance_simulation_steps,
    get_or_create_simulation_session,
)

router = APIRouter(prefix="/simulation", tags=["Simulation"])


@router.post(
    "/start",
    response_model=dict,
    summary="Start or advance building simulation steps",
)
def start_simulation(
    payload: SimulationStartRequest,
    request: Request,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    building = authorize_building_access(
        db,
        payload.building_id,
        current_user,
        require_write=True,
        with_zones=True,
        request=request,
    )
    if not expensive_op_limiter.allow(f"simulation:{current_user.id}"):
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Simulation rate limit exceeded. Please wait briefly before retrying.",
        )
    settings = get_building_settings_or_create(db, building)
    settings.simulation_speed = payload.speed_multiplier

    session, new_readings = advance_simulation_steps(
        db=db,
        building=building,
        settings=settings,
        steps=payload.steps_to_advance,
        speed_multiplier=payload.speed_multiplier,
        seed=payload.seed,
    )
    return {
        "session": SimulationStatusResponse.model_validate(session).model_dump(mode="json"),
        "generated_steps": len(new_readings),
        "latest_reading": (
            SensorReadingResponse.model_validate(new_readings[-1]).model_dump(mode="json")
            if new_readings
            else None
        ),
    }


@router.post(
    "/stop",
    response_model=SimulationStatusResponse,
    summary="Stop an active building simulation session",
)
def stop_simulation(
    payload: SimulationStopRequest,
    request: Request,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    building = authorize_building_access(
        db,
        payload.building_id,
        current_user,
        require_write=True,
        with_zones=True,
        request=request,
    )
    settings = get_building_settings_or_create(db, building)
    session = get_or_create_simulation_session(db, building, settings)
    session.status = "stopped"
    session.stopped_at = utc_now()
    db.commit()
    db.refresh(session)
    return SimulationStatusResponse.model_validate(session)


@router.get(
    "/status/{building_id}",
    response_model=SimulationStatusResponse,
    summary="Get current simulation session status for a building",
)
def get_simulation_status(
    building_id: int,
    request: Request,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    building = authorize_building_access(
        db, building_id, current_user, require_write=False, request=request
    )
    settings = get_building_settings_or_create(db, building)
    session = get_or_create_simulation_session(db, building, settings)
    db.commit()
    return SimulationStatusResponse.model_validate(session)
