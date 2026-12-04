from typing import Optional

from fastapi import Request
from sqlalchemy.orm import Session

from app.core.logging import logger
from app.models.security import SecurityAuditLog


def extract_client_ip(request: Optional[Request]) -> str:
    if request is None:
        return "internal"
    if request.client and request.client.host:
        return str(request.client.host)[:64]
    return "unknown"


def log_security_event(
    db: Session,
    event_type: str,
    *,
    actor_user_id: Optional[int] = None,
    actor_email: Optional[str] = None,
    request: Optional[Request] = None,
    details: str = "",
) -> None:
    """Persist security audit record without storing passwords, tokens, or secrets."""
    client_ip = extract_client_ip(request)
    path = request.url.path if request is not None else ""
    safe_details = details[:500]
    logger.warning(
        "SECURITY | type=%s | actor=%s | ip=%s | path=%s | %s",
        event_type,
        actor_email or actor_user_id or "anonymous",
        client_ip,
        path,
        safe_details,
    )
    try:
        db.add(
            SecurityAuditLog(
                event_type=event_type,
                actor_user_id=actor_user_id,
                actor_email=actor_email,
                client_ip=client_ip,
                path=path[:255],
                details=safe_details,
            )
        )
        db.commit()
    except Exception:
        db.rollback()
