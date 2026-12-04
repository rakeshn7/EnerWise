from datetime import datetime, timezone
from typing import Optional

from fastapi import APIRouter, Body, Depends, HTTPException, Request, status
import jwt
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import get_current_user, get_current_user_and_claims
from app.core.rate_limit import login_guard
from app.core.security import (
    create_access_token,
    create_refresh_token,
    decode_access_token,
    hash_password,
    verify_password,
)
from app.database.session import get_db
from app.models.security import RevokedToken
from app.models.user import User
from app.schemas.auth import (
    AuthTokenResponse,
    LogoutRequest,
    RefreshTokenRequest,
    UserLoginRequest,
    UserRegisterRequest,
    UserResponse,
)
from app.services.security_audit import extract_client_ip, log_security_event

router = APIRouter(prefix="/auth", tags=["Authentication"])


@router.post(
    "/register",
    response_model=AuthTokenResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Register a new facility operator account",
)
def register(
    payload: UserRegisterRequest,
    request: Request,
    db: Session = Depends(get_db),
):
    normalized_email = payload.email.lower()
    existing = db.scalar(select(User).where(User.email == normalized_email))
    if existing is not None:
        log_security_event(
            db,
            "register_conflict",
            actor_email=normalized_email,
            request=request,
            details="Duplicate registration rejected.",
        )
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Unable to complete registration with the provided details.",
        )

    user = User(
        email=normalized_email,
        full_name=payload.full_name.strip(),
        hashed_password=hash_password(payload.password),
        role="facility_manager",
        is_active=True,
    )
    db.add(user)
    db.commit()
    db.refresh(user)

    claims = {"email": user.email, "role": user.role}
    token = create_access_token(str(user.id), claims)
    refresh = create_refresh_token(str(user.id), claims)
    return AuthTokenResponse(
        access_token=token,
        refresh_token=refresh,
        user=UserResponse.model_validate(user),
    )


@router.post(
    "/login",
    response_model=AuthTokenResponse,
    summary="Authenticate and issue JWT access and refresh tokens",
)
def login(
    payload: UserLoginRequest,
    request: Request,
    db: Session = Depends(get_db),
):
    client_ip = extract_client_ip(request)
    normalized_email = payload.email.lower()

    if login_guard.is_blocked(client_ip, normalized_email):
        log_security_event(
            db,
            "rate_limit",
            actor_email=normalized_email,
            request=request,
            details="Login brute-force protection triggered.",
        )
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Too many failed login attempts. Please try again later.",
            headers={"Retry-After": "60"},
        )

    user = db.scalar(select(User).where(User.email == normalized_email))
    if user is None or not verify_password(payload.password, user.hashed_password) or not user.is_active:
        login_guard.record_failure(client_ip, normalized_email)
        log_security_event(
            db,
            "login_failed",
            actor_email=normalized_email,
            request=request,
            details="Invalid credentials or inactive account.",
        )
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid email or password.",
        )

    login_guard.record_success(client_ip, normalized_email)
    claims = {"email": user.email, "role": user.role}
    token = create_access_token(str(user.id), claims)
    refresh = create_refresh_token(str(user.id), claims)
    return AuthTokenResponse(
        access_token=token,
        refresh_token=refresh,
        user=UserResponse.model_validate(user),
    )


@router.post(
    "/refresh",
    response_model=AuthTokenResponse,
    summary="Refresh an access token using a valid refresh token",
)
def refresh_access_token(
    payload: RefreshTokenRequest,
    request: Request,
    db: Session = Depends(get_db),
):
    try:
        claims = decode_access_token(payload.refresh_token, expected_type="refresh")
        user_id = int(claims["sub"])
        jti = str(claims["jti"])
    except (jwt.PyJWTError, KeyError, ValueError):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or expired refresh token.",
        )

    if db.scalar(select(RevokedToken.id).where(RevokedToken.jti == jti)) is not None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Refresh token has been revoked.",
        )

    user = db.get(User, user_id)
    if user is None or not user.is_active:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="User account not found or inactive.",
        )

    new_claims = {"email": user.email, "role": user.role}
    return AuthTokenResponse(
        access_token=create_access_token(str(user.id), new_claims),
        refresh_token=payload.refresh_token,
        user=UserResponse.model_validate(user),
    )


@router.post(
    "/logout",
    status_code=status.HTTP_200_OK,
    summary="Revoke the current access token",
)
def logout(
    request: Request,
    payload: Optional[LogoutRequest] = Body(default=None),
    user_and_claims: tuple[User, dict] = Depends(get_current_user_and_claims),
    db: Session = Depends(get_db),
):
    user, claims = user_and_claims
    jti = str(claims["jti"])
    exp_ts = claims.get("exp")
    exp_dt = (
        datetime.fromtimestamp(float(exp_ts), tz=timezone.utc)
        if exp_ts is not None
        else datetime.now(timezone.utc)
    )
    added = False
    if db.scalar(select(RevokedToken.id).where(RevokedToken.jti == jti)) is None:
        db.add(RevokedToken(jti=jti, user_id=user.id, expires_at=exp_dt))
        added = True

    if payload is not None and payload.refresh_token:
        try:
            ref_claims = decode_access_token(
                payload.refresh_token, expected_type="refresh"
            )
            ref_jti = str(ref_claims["jti"])
            ref_exp_ts = ref_claims.get("exp")
            ref_exp_dt = (
                datetime.fromtimestamp(float(ref_exp_ts), tz=timezone.utc)
                if ref_exp_ts is not None
                else datetime.now(timezone.utc)
            )
            if (
                int(ref_claims["sub"]) == user.id
                and db.scalar(
                    select(RevokedToken.id).where(RevokedToken.jti == ref_jti)
                )
                is None
            ):
                db.add(RevokedToken(jti=ref_jti, user_id=user.id, expires_at=ref_exp_dt))
                added = True
        except (jwt.PyJWTError, KeyError, ValueError):
            pass

    if added:
        db.commit()
    log_security_event(
        db,
        "token_revoked",
        actor_user_id=user.id,
        actor_email=user.email,
        request=request,
        details="Operator signed out and revoked access token.",
    )
    return {"status": "logged_out"}


@router.get(
    "/me",
    response_model=UserResponse,
    summary="Get the authenticated user profile",
)
def read_current_user(current_user: User = Depends(get_current_user)):
    return UserResponse.model_validate(current_user)
