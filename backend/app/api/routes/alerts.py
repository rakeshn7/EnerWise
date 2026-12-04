from typing import List

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import desc, select
from sqlalchemy.orm import Session

from app.api.deps import get_building_or_404, get_current_user
from app.core.security import utc_now
from app.database.session import get_db
from app.models.operations import SystemAlert
from app.models.user import User
from app.schemas.operations import SystemAlertResponse

router = APIRouter(prefix="/alerts", tags=["Safety & Alerts"])


@router.get(
    "/{building_id}",
    response_model=List[SystemAlertResponse],
    summary="List system safety and operational alerts for a building",
)
def list_alerts(
    building_id: int,
    include_resolved: bool = Query(default=True),
    limit: int = Query(default=50, ge=1, le=200),
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
):
    get_building_or_404(db, building_id)
    stmt = select(SystemAlert).where(SystemAlert.building_id == building_id)
    if not include_resolved:
        stmt = stmt.where(SystemAlert.is_resolved.is_(False))
    rows = db.scalars(
        stmt.order_by(desc(SystemAlert.created_at), desc(SystemAlert.id)).limit(limit)
    ).all()
    return [SystemAlertResponse.model_validate(r) for r in rows]


@router.post(
    "/{alert_id}/resolve",
    response_model=SystemAlertResponse,
    summary="Acknowledge and resolve a system alert",
)
def resolve_alert(
    alert_id: int,
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
):
    alert = db.get(SystemAlert, alert_id)
    if alert is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Alert {alert_id} not found.",
        )
    alert.is_resolved = True
    alert.resolved_at = utc_now()
    db.commit()
    db.refresh(alert)
    return SystemAlertResponse.model_validate(alert)
