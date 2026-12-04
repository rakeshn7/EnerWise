from typing import List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from sqlalchemy import desc, or_, select
from sqlalchemy.orm import Session

from app.api.deps import (
    authorize_building_access,
    get_building_settings_or_create,
    get_current_user,
)
from app.database.session import get_db
from app.models.advanced import ControlApprovalRequest
from app.models.building import Building
from app.models.user import User
from app.schemas.advanced import ApprovalActionRequest, ApprovalResponse
from app.services.approval_service import review_approval_request

router = APIRouter(prefix="/approvals", tags=["Human Approvals"])


@router.get(
    "",
    response_model=List[ApprovalResponse],
    summary="List human-in-the-loop control approval requests",
)
def list_approvals(
    request: Request,
    building_id: Optional[int] = Query(default=None),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    stmt = select(ControlApprovalRequest)
    if building_id is not None:
        authorize_building_access(
            db, building_id, current_user, require_write=False, request=request
        )
        stmt = stmt.where(ControlApprovalRequest.building_id == building_id)
    elif current_user.role != "admin":
        stmt = stmt.join(
            Building, ControlApprovalRequest.building_id == Building.id
        ).where(
            or_(
                Building.created_by == current_user.id,
                Building.is_shared_demo.is_(True),
            )
        )
    rows = db.scalars(
        stmt.order_by(desc(ControlApprovalRequest.created_at), desc(ControlApprovalRequest.id)).limit(50)
    ).all()
    return [ApprovalResponse.model_validate(r) for r in rows]


@router.post(
    "/{approval_id}/approve",
    response_model=ApprovalResponse,
    summary="Approve (or safety-bounded override) a recommended HVAC action",
)
def approve_request(
    approval_id: int,
    request: Request,
    payload: ApprovalActionRequest = ApprovalActionRequest(),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    req = db.get(ControlApprovalRequest, approval_id)
    if req is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Approval request {approval_id} not found.",
        )
    building = authorize_building_access(
        db, req.building_id, current_user, require_write=True, request=request
    )
    settings = get_building_settings_or_create(db, building)
    updated = review_approval_request(
        db,
        req,
        building,
        settings,
        reviewer=current_user,
        approved=True,
        override_setpoint_c=payload.override_setpoint_c,
        decision_notes=payload.decision_notes,
    )
    return ApprovalResponse.model_validate(updated)


@router.post(
    "/{approval_id}/reject",
    response_model=ApprovalResponse,
    summary="Reject a proposed HVAC control recommendation",
)
def reject_request(
    approval_id: int,
    request: Request,
    payload: ApprovalActionRequest = ApprovalActionRequest(),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    req = db.get(ControlApprovalRequest, approval_id)
    if req is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Approval request {approval_id} not found.",
        )
    building = authorize_building_access(
        db, req.building_id, current_user, require_write=True, request=request
    )
    settings = get_building_settings_or_create(db, building)
    updated = review_approval_request(
        db,
        req,
        building,
        settings,
        reviewer=current_user,
        approved=False,
        decision_notes=payload.decision_notes,
    )
    return ApprovalResponse.model_validate(updated)
