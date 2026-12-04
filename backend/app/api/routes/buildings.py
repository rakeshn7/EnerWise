from typing import List

from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy import or_, select
from sqlalchemy.orm import Session, selectinload

from app.api.deps import authorize_building_access, get_current_user, require_roles
from app.database.seed import (
    create_default_zones_and_settings,
    populate_initial_building_history,
)
from app.database.session import get_db
from app.models.building import Building
from app.models.user import User
from app.schemas.building import BuildingCreate, BuildingResponse, BuildingUpdate

router = APIRouter(prefix="/buildings", tags=["Buildings"])


@router.get(
    "",
    response_model=List[BuildingResponse],
    summary="List all configured buildings",
)
def list_buildings(
    skip: int = 0,
    limit: int = 50,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    stmt = (
        select(Building)
        .options(selectinload(Building.zones))
        .order_by(Building.id)
    )
    if current_user.role != "admin":
        stmt = stmt.where(
            or_(
                Building.created_by == current_user.id,
                Building.is_shared_demo.is_(True),
            )
        )
    stmt = stmt.offset(max(0, skip)).limit(min(100, max(1, limit)))
    return list(db.scalars(stmt).all())


@router.post(
    "",
    response_model=BuildingResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Create a new Airport or Hotel building",
)
def create_building(
    payload: BuildingCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("admin", "facility_manager")),
):
    building = Building(**payload.model_dump(), created_by=current_user.id)
    db.add(building)
    db.flush()

    settings = create_default_zones_and_settings(db, building)
    populate_initial_building_history(
        db, building, settings, hours=48, seed=42 + building.id
    )
    db.commit()

    created = db.scalar(
        select(Building)
        .options(selectinload(Building.zones))
        .where(Building.id == building.id)
    )
    return created


@router.get(
    "/{building_id}",
    response_model=BuildingResponse,
    summary="Retrieve building details and zones",
)
def get_building(
    building_id: int,
    request: Request,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    return authorize_building_access(
        db, building_id, current_user, require_write=False, with_zones=True, request=request
    )


@router.put(
    "/{building_id}",
    response_model=BuildingResponse,
    summary="Update building configuration",
)
def update_building(
    building_id: int,
    payload: BuildingUpdate,
    request: Request,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    building = authorize_building_access(
        db, building_id, current_user, require_write=True, request=request
    )
    updates = payload.model_dump(exclude_unset=True)

    new_min = updates.get("comfort_temp_min_c", building.comfort_temp_min_c)
    new_max = updates.get("comfort_temp_max_c", building.comfort_temp_max_c)
    if new_min >= new_max:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="comfort_temp_min_c must be less than comfort_temp_max_c.",
        )

    for field_name, value in updates.items():
        setattr(building, field_name, value)

    if building.settings is not None:
        if "comfort_temp_min_c" in updates:
            building.settings.temp_min_c = building.comfort_temp_min_c
        if "comfort_temp_max_c" in updates:
            building.settings.temp_max_c = building.comfort_temp_max_c
        if "min_ventilation_pct" in updates:
            building.settings.ventilation_min_pct = building.min_ventilation_pct
        if "hvac_capacity_kw" in updates:
            building.settings.hvac_max_power_kw = building.hvac_capacity_kw

    db.commit()
    updated = db.scalar(
        select(Building)
        .options(selectinload(Building.zones))
        .where(Building.id == building_id)
    )
    return updated


@router.delete(
    "/{building_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Delete a building and its associated records",
)
def delete_building(
    building_id: int,
    request: Request,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    building = authorize_building_access(
        db, building_id, current_user, require_write=True, request=request
    )
    db.delete(building)
    db.commit()
    return None
