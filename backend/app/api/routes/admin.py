from typing import List

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from sqlalchemy import desc, select
from sqlalchemy.orm import Session

from app.api.deps import require_roles
from app.core.security import ensure_utc
from app.database.session import get_db
from app.models.security import SecurityAuditLog
from app.models.user import User
from app.schemas.auth import RoleUpdateRequest, UserResponse
from app.services.security_audit import log_security_event

router = APIRouter(prefix="/admin", tags=["Administration"])


@router.get(
    "/users",
    response_model=List[UserResponse],
    summary="List registered users (Admin only)",
)
def list_users(
    limit: int = Query(default=50, ge=1, le=200),
    admin_user: User = Depends(require_roles("admin")),
    db: Session = Depends(get_db),
):
    _ = admin_user
    users = db.scalars(select(User).order_by(User.id).limit(limit)).all()
    return [UserResponse.model_validate(u) for u in users]


@router.put(
    "/users/{user_id}/role",
    response_model=UserResponse,
    summary="Update a user's RBAC role or active status (Admin only)",
)
def update_user_role(
    user_id: int,
    payload: RoleUpdateRequest,
    request: Request,
    admin_user: User = Depends(require_roles("admin")),
    db: Session = Depends(get_db),
):
    target = db.get(User, user_id)
    if target is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"User {user_id} not found.",
        )
    target.role = payload.role
    if payload.is_active is not None:
        target.is_active = payload.is_active
    db.commit()
    db.refresh(target)
    log_security_event(
        db,
        "admin_action",
        actor_user_id=admin_user.id,
        actor_email=admin_user.email,
        request=request,
        details=f"Updated user {target.id} role={target.role} active={target.is_active}",
    )
    return UserResponse.model_validate(target)


@router.get(
    "/security-logs",
    response_model=List[dict],
    summary="View recent security audit logs (Admin only)",
)
def list_security_logs(
    limit: int = Query(default=50, ge=1, le=200),
    admin_user: User = Depends(require_roles("admin")),
    db: Session = Depends(get_db),
):
    _ = admin_user
    logs = db.scalars(
        select(SecurityAuditLog)
        .order_by(desc(SecurityAuditLog.created_at), desc(SecurityAuditLog.id))
        .limit(limit)
    ).all()
    return [
        {
            "id": l.id,
            "event_type": l.event_type,
            "actor_user_id": l.actor_user_id,
            "actor_email": l.actor_email,
            "client_ip": l.client_ip,
            "path": l.path,
            "details": l.details,
            "created_at": ensure_utc(l.created_at).isoformat(),
        }
        for l in logs
    ]
