import json
from typing import List

from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy import desc, select
from sqlalchemy.orm import Session

from app.api.deps import (
    authorize_building_access,
    get_building_settings_or_create,
    get_current_user,
)
from app.core.rate_limit import expensive_op_limiter
from app.database.session import get_db
from app.models.advanced import PreconditioningPlan
from app.models.telemetry import SensorReading
from app.models.user import User
from app.schemas.advanced import PreconditioningPlanResponse, PreconditioningRequest
from app.services.events_service import ensure_default_events_seeded
from app.services.preconditioning_service import analyze_and_recommend_preconditioning

router = APIRouter(prefix="/preconditioning", tags=["Pre-Conditioning"])


def _to_plan_response(p: PreconditioningPlan) -> PreconditioningPlanResponse:
    return PreconditioningPlanResponse(
        id=p.id,
        building_id=p.building_id,
        surge_event_id=p.surge_event_id,
        surge_timestamp=p.surge_timestamp,
        surge_occupants=p.surge_occupants,
        precondition_start=p.precondition_start,
        precondition_end=p.precondition_end,
        target_zones=json.loads(p.target_zones_json or "[]"),
        recommended_setpoint_c=p.recommended_setpoint_c,
        expected_peak_kw_reduction=p.expected_peak_kw_reduction,
        expected_cost_savings=p.expected_cost_savings,
        tariff_at_precondition=p.tariff_at_precondition,
        tariff_at_surge=p.tariff_at_surge,
        safety_status=p.safety_status,
        mode=p.mode,
        status=p.status,
        explanation=p.explanation,
        created_at=p.created_at,
    )


@router.post(
    "/analyze",
    response_model=List[PreconditioningPlanResponse],
    summary="Preview upcoming occupancy surges and tariff-aware pre-conditioning windows without saving",
)
def analyze_preconditioning(
    payload: PreconditioningRequest,
    request: Request,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    building = authorize_building_access(
        db, payload.building_id, current_user, require_write=False, request=request
    )
    if not expensive_op_limiter.allow(f"precond_preview:{current_user.id}"):
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Pre-conditioning preview rate limit exceeded.",
        )
    settings = get_building_settings_or_create(db, building)
    ensure_default_events_seeded(db, building)
    latest = db.scalar(
        select(SensorReading)
        .where(SensorReading.building_id == building.id)
        .order_by(desc(SensorReading.recorded_at))
        .limit(1)
    )
    plans = analyze_and_recommend_preconditioning(
        db,
        building,
        settings,
        start_time=latest.recorded_at if latest else None,
        current_indoor_temp_c=latest.indoor_temp_c if latest else None,
        lookahead_hours=payload.lookahead_hours,
        mode=payload.mode,
        save_records=False,
    )
    # Assign temporary display IDs for preview responses
    responses = []
    for idx, p in enumerate(plans):
        p.id = idx + 1
        p.created_at = p.precondition_start
        responses.append(_to_plan_response(p))
    return responses


@router.post(
    "/recommend",
    response_model=List[PreconditioningPlanResponse],
    status_code=status.HTTP_201_CREATED,
    summary="Generate and persist safety-validated pre-conditioning recommendations",
)
def recommend_preconditioning(
    payload: PreconditioningRequest,
    request: Request,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    building = authorize_building_access(
        db, payload.building_id, current_user, require_write=True, request=request
    )
    if not expensive_op_limiter.allow(f"precond_recommend:{current_user.id}"):
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Pre-conditioning rate limit exceeded.",
        )
    settings = get_building_settings_or_create(db, building)
    ensure_default_events_seeded(db, building)
    latest = db.scalar(
        select(SensorReading)
        .where(SensorReading.building_id == building.id)
        .order_by(desc(SensorReading.recorded_at))
        .limit(1)
    )
    plans = analyze_and_recommend_preconditioning(
        db,
        building,
        settings,
        start_time=latest.recorded_at if latest else None,
        current_indoor_temp_c=latest.indoor_temp_c if latest else None,
        lookahead_hours=payload.lookahead_hours,
        mode=payload.mode,
        save_records=True,
    )
    return [_to_plan_response(p) for p in plans]


@router.get(
    "/history/{building_id}",
    response_model=List[PreconditioningPlanResponse],
    summary="Get stored pre-conditioning recommendations for a building",
)
def get_preconditioning_history(
    building_id: int,
    request: Request,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    authorize_building_access(
        db, building_id, current_user, require_write=False, request=request
    )
    rows = db.scalars(
        select(PreconditioningPlan)
        .where(PreconditioningPlan.building_id == building_id)
        .order_by(desc(PreconditioningPlan.created_at), desc(PreconditioningPlan.id))
        .limit(30)
    ).all()
    return [_to_plan_response(r) for r in rows]
