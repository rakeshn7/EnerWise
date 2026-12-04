from fastapi import APIRouter
from sqlalchemy import text

from app.api.routes import (
    admin,
    alerts,
    analytics,
    approvals,
    auth,
    buildings,
    events,
    forecast,
    integrations,
    monitoring,
    optimization,
    preconditioning,
    reports,
    rl,
    safety,
    settings,
    simulation,
    verification,
)
from app.core.cache import cache_service
from app.core.config import get_settings
from app.database.session import engine

api_router = APIRouter(prefix="/api")

api_router.include_router(auth.router)
api_router.include_router(buildings.router)
api_router.include_router(monitoring.router)
api_router.include_router(simulation.router)
api_router.include_router(forecast.router)
api_router.include_router(optimization.router)
api_router.include_router(analytics.router)
api_router.include_router(settings.router)
api_router.include_router(alerts.router)
api_router.include_router(rl.router)
api_router.include_router(events.router)
api_router.include_router(preconditioning.router)
api_router.include_router(safety.router)
api_router.include_router(verification.router)
api_router.include_router(approvals.router)
api_router.include_router(reports.router)
api_router.include_router(integrations.router)
api_router.include_router(admin.router)


@api_router.get("/health", tags=["System"])
def health_check():
    db_ok = False
    dialect = engine.dialect.name
    try:
        with engine.connect() as conn:
            conn.execute(text("SELECT 1"))
        db_ok = True
    except Exception:
        db_ok = False

    return {
        "status": "ok" if db_ok else "degraded",
        "app_name": get_settings().APP_NAME,
        "database_connected": db_ok,
        "database_dialect": dialect,
        "redis_connected": cache_service.is_redis_connected,
    }
