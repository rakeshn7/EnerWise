from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy.orm import Session

from app.api.deps import (
    authorize_building_access,
    get_building_settings_or_create,
    get_current_user,
)
from app.database.session import get_db
from app.models.user import User
from app.schemas.building import BuildingSettingsResponse, BuildingSettingsUpdate

router = APIRouter(prefix="/settings", tags=["Settings"])


@router.get(
    "/{building_id}",
    response_model=BuildingSettingsResponse,
    summary="Get comfort, tariff, emissions, and simulation settings for a building",
)
def get_settings_for_building(
    building_id: int,
    request: Request,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    building = authorize_building_access(
        db, building_id, current_user, require_write=False, request=request
    )
    settings = get_building_settings_or_create(db, building)
    db.commit()
    db.refresh(settings)
    return BuildingSettingsResponse.model_validate(settings)


@router.put(
    "/{building_id}",
    response_model=BuildingSettingsResponse,
    summary="Update comfort, tariff, emissions, and simulation settings for a building",
)
def update_settings_for_building(
    building_id: int,
    payload: BuildingSettingsUpdate,
    request: Request,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    building = authorize_building_access(
        db, building_id, current_user, require_write=True, request=request
    )
    settings = get_building_settings_or_create(db, building)
    updates = payload.model_dump(exclude_unset=True)

    new_t_min = updates.get("temp_min_c", settings.temp_min_c)
    new_t_max = updates.get("temp_max_c", settings.temp_max_c)
    if new_t_min >= new_t_max:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="temp_min_c must be less than temp_max_c.",
        )

    new_h_min = updates.get("humidity_min_pct", settings.humidity_min_pct)
    new_h_max = updates.get("humidity_max_pct", settings.humidity_max_pct)
    if new_h_min >= new_h_max:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="humidity_min_pct must be less than humidity_max_pct.",
        )

    new_sp_min = updates.get("hvac_min_setpoint_c", settings.hvac_min_setpoint_c)
    new_sp_max = updates.get("hvac_max_setpoint_c", settings.hvac_max_setpoint_c)
    if new_sp_min >= new_sp_max:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="hvac_min_setpoint_c must be less than hvac_max_setpoint_c.",
        )

    for key, val in updates.items():
        setattr(settings, key, val)

    # Keep building comfort summary aligned with settings
    building.comfort_temp_min_c = settings.temp_min_c
    building.comfort_temp_max_c = settings.temp_max_c
    building.min_ventilation_pct = settings.ventilation_min_pct

    db.commit()
    db.refresh(settings)
    return BuildingSettingsResponse.model_validate(settings)
