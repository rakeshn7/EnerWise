from typing import List

from fastapi import APIRouter, Depends, Query, Request
from sqlalchemy import desc, select
from sqlalchemy.orm import Session

from app.api.deps import (
    authorize_building_access,
    get_building_settings_or_create,
    get_current_user,
)
from app.core.security import utc_now
from app.database.session import get_db
from app.models.advanced import SafetyValidationLog
from app.models.telemetry import SensorReading
from app.models.user import User
from app.safety.shield import DeterministicSafetyShield, ProposedHVACAction, SensorSnapshot
from app.schemas.advanced import SafetyValidateRequest, SafetyValidationLogResponse

router = APIRouter(prefix="/safety", tags=["Safety Shield"])


@router.post(
    "/validate",
    response_model=SafetyValidationLogResponse,
    summary="Validate a proposed HVAC control action through the independent Deterministic Safety Shield",
)
def validate_action(
    payload: SafetyValidateRequest,
    request: Request,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    building = authorize_building_access(
        db, payload.building_id, current_user, require_write=True, request=request
    )
    settings = get_building_settings_or_create(db, building)
    latest = db.scalar(
        select(SensorReading)
        .where(SensorReading.building_id == building.id)
        .order_by(desc(SensorReading.recorded_at))
        .limit(1)
    )

    snap = SensorSnapshot(
        indoor_temp_c=payload.indoor_temp_c if payload.indoor_temp_c is not None else (latest.indoor_temp_c if latest else 22.8),
        outdoor_temp_c=payload.outdoor_temp_c if payload.outdoor_temp_c is not None else (latest.outdoor_temp_c if latest else 28.0),
        humidity_pct=payload.humidity_pct if payload.humidity_pct is not None else (latest.humidity_pct if latest else 50.0),
        occupancy_count=payload.occupancy_count if payload.occupancy_count is not None else (latest.occupancy_count if latest else 400),
        hour_of_day=utc_now().hour,
        tariff_per_kwh=latest.tariff_per_kwh if latest else settings.electricity_tariff_per_kwh,
        current_setpoint_c=payload.current_setpoint_c if payload.current_setpoint_c is not None else (latest.hvac_setpoint_c if latest else 22.5),
    )

    shield = DeterministicSafetyShield(building, settings)
    res = shield.validate(
        snap,
        ProposedHVACAction(
            source_controller=payload.source_controller,
            setpoint_c=payload.proposed_setpoint_c,
            ventilation_pct=payload.proposed_ventilation_pct,
            predicted_hvac_power_kw=payload.predicted_hvac_power_kw,
        ),
    )

    log = SafetyValidationLog(
        building_id=building.id,
        source_controller=res.source_controller,
        proposed_setpoint_c=res.proposed_setpoint_c,
        proposed_ventilation_pct=res.proposed_ventilation_pct,
        final_setpoint_c=res.final_setpoint_c,
        final_ventilation_pct=res.final_ventilation_pct,
        decision=res.decision,
        comfort_ok=res.comfort_ok,
        ventilation_ok=res.ventilation_ok,
        equipment_ok=res.equipment_ok,
        rate_of_change_ok=res.rate_of_change_ok,
        sensor_valid=res.sensor_valid,
        reason=res.reason,
    )
    db.add(log)
    db.commit()
    db.refresh(log)
    return SafetyValidationLogResponse.model_validate(log)


@router.get(
    "/history/{building_id}",
    response_model=List[SafetyValidationLogResponse],
    summary="List safety shield audit records for a building",
)
def get_safety_history(
    building_id: int,
    request: Request,
    limit: int = Query(default=40, ge=1, le=200),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    authorize_building_access(
        db, building_id, current_user, require_write=False, request=request
    )
    rows = db.scalars(
        select(SafetyValidationLog)
        .where(SafetyValidationLog.building_id == building_id)
        .order_by(desc(SafetyValidationLog.created_at), desc(SafetyValidationLog.id))
        .limit(limit)
    ).all()
    return [SafetyValidationLogResponse.model_validate(r) for r in rows]


@router.get(
    "/status/{building_id}",
    response_model=dict,
    summary="Get aggregated Safety Shield statistics for a building",
)
def get_safety_status(
    building_id: int,
    request: Request,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    building = authorize_building_access(
        db, building_id, current_user, require_write=False, request=request
    )
    settings = get_building_settings_or_create(db, building)
    logs = list(
        db.scalars(
            select(SafetyValidationLog)
            .where(SafetyValidationLog.building_id == building.id)
            .order_by(desc(SafetyValidationLog.created_at))
            .limit(200)
        ).all()
    )
    permitted = sum(1 for l in logs if l.decision == "PERMITTED")
    corrected = sum(1 for l in logs if l.decision == "CORRECTED")
    rejected_or_fallback = sum(
        1 for l in logs if l.decision in {"REJECTED", "FALLBACK_TO_RBC"}
    )
    return {
        "building_id": building.id,
        "total_checks": len(logs),
        "permitted_count": permitted,
        "corrected_count": corrected,
        "rejected_or_fallback_count": rejected_or_fallback,
        "latest_decision": logs[0].decision if logs else "PERMITTED",
        "latest_reason": logs[0].reason if logs else "Deterministic safety shield armed and ready.",
        "configured_bounds": {
            "temp_min_c": settings.temp_min_c,
            "temp_max_c": settings.temp_max_c,
            "ventilation_min_pct": settings.ventilation_min_pct,
            "hvac_min_setpoint_c": settings.hvac_min_setpoint_c,
            "hvac_max_setpoint_c": settings.hvac_max_setpoint_c,
            "hvac_max_power_kw": settings.hvac_max_power_kw,
            "max_setpoint_step_c": settings.max_setpoint_step_c,
        },
    }
