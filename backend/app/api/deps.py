from typing import Callable, Optional
from fastapi import Depends, HTTPException, Request, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
import jwt
from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from app.core.security import decode_access_token
from app.database.session import get_db
from app.models.building import Building, BuildingSettings
from app.models.security import RevokedToken
from app.models.user import User
from app.services.security_audit import log_security_event

bearer_scheme = HTTPBearer(auto_error=False)


def get_current_user_and_claims(
    request: Request,
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
    db: Session = Depends(get_db),
) -> tuple[User, dict]:
    if credentials is None or not credentials.credentials:
        log_security_event(
            db,
            "unauthorized_access",
            request=request,
            details="Missing Bearer token.",
        )
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication required. Provide a valid Bearer token.",
        )
    try:
        payload = decode_access_token(credentials.credentials, expected_type="access")
        user_id = int(payload["sub"])
        jti = str(payload["jti"])
    except (jwt.PyJWTError, KeyError, ValueError):
        log_security_event(
            db,
            "unauthorized_access",
            request=request,
            details="Invalid or expired Bearer token.",
        )
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or expired authentication token.",
        )

    revoked = db.scalar(select(RevokedToken.id).where(RevokedToken.jti == jti))
    if revoked is not None:
        log_security_event(
            db,
            "unauthorized_access",
            actor_user_id=user_id,
            request=request,
            details="Attempted reuse of revoked token.",
        )
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication token has been revoked. Please sign in again.",
        )

    user = db.get(User, user_id)
    if user is None or not user.is_active:
        log_security_event(
            db,
            "unauthorized_access",
            actor_user_id=user_id,
            request=request,
            details="Token references inactive or missing user.",
        )
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="User account not found or inactive.",
        )
    return user, payload


def get_current_user(
    user_and_claims: tuple[User, dict] = Depends(get_current_user_and_claims),
) -> User:
    return user_and_claims[0]


def require_roles(*allowed_roles: str) -> Callable[[User, Request, Session], User]:
    def _role_guard(
        request: Request,
        current_user: User = Depends(get_current_user),
        db: Session = Depends(get_db),
    ) -> User:
        if current_user.role not in allowed_roles:
            log_security_event(
                db,
                "permission_denied",
                actor_user_id=current_user.id,
                actor_email=current_user.email,
                request=request,
                details=f"Role '{current_user.role}' lacks permission; required: {allowed_roles}",
            )
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="You do not have permission to perform this operation.",
            )
        return current_user

    return _role_guard


def authorize_building_access(
    db: Session,
    building_id: int,
    current_user: User,
    *,
    require_write: bool = False,
    with_zones: bool = False,
    request: Optional[Request] = None,
) -> Building:
    stmt = select(Building).where(Building.id == building_id)
    if with_zones:
        stmt = stmt.options(selectinload(Building.zones))
    building = db.scalar(stmt)
    if building is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Building {building_id} not found.",
        )

    if current_user.role == "admin":
        return building

    if current_user.role == "viewer":
        if require_write:
            log_security_event(
                db,
                "permission_denied",
                actor_user_id=current_user.id,
                actor_email=current_user.email,
                request=request,
                details=f"Read-only viewer attempted write on building {building_id}.",
            )
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Read-only viewers cannot modify buildings or execute control actions.",
            )
        if building.created_by == current_user.id or building.is_shared_demo:
            return building

    if current_user.role == "facility_manager":
        if building.created_by == current_user.id or (
            not require_write and building.is_shared_demo
        ):
            return building

    log_security_event(
        db,
        "permission_denied",
        actor_user_id=current_user.id,
        actor_email=current_user.email,
        request=request,
        details=f"IDOR blocked: user {current_user.id} attempted access to building {building_id}.",
    )
    raise HTTPException(
        status_code=status.HTTP_403_FORBIDDEN,
        detail="Access denied to the requested building.",
    )


def get_building_or_404(db: Session, building_id: int) -> Building:
    building = db.get(Building, building_id)
    if building is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Building {building_id} not found.",
        )
    return building


def get_building_settings_or_create(
    db: Session, building: Building
) -> BuildingSettings:
    settings = db.scalar(
        select(BuildingSettings).where(BuildingSettings.building_id == building.id)
    )
    if settings is None:
        settings = BuildingSettings(
            building_id=building.id,
            temp_min_c=building.comfort_temp_min_c,
            temp_max_c=building.comfort_temp_max_c,
            ventilation_min_pct=building.min_ventilation_pct,
            hvac_max_power_kw=building.hvac_capacity_kw,
        )
        db.add(settings)
        db.flush()
    return settings
