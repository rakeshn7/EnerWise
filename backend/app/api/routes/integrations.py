from fastapi import APIRouter, Depends

from app.api.deps import get_building_or_404, get_current_user
from app.core.config import get_settings
from app.core.security import utc_now
from app.database.session import get_db
from app.integrations.adapters import (
    OpenMeteoWeatherAdapter,
    get_external_integrations_status,
)
from app.integrations.dataset_importer import SUPPORTED_DATASET_SCHEMAS
from app.models.user import User
from sqlalchemy.orm import Session

router = APIRouter(prefix="/integrations", tags=["External Integrations"])


@router.get(
    "/status",
    response_model=dict,
    summary="Report availability and setup instructions for external weather and co-simulation adapters",
)
def integration_status(_: User = Depends(get_current_user)):
    return {
        "adapters": get_external_integrations_status(),
        "public_dataset_schemas": SUPPORTED_DATASET_SCHEMAS,
    }


@router.get(
    "/weather/{building_id}",
    response_model=dict,
    summary="Fetch hourly weather forecast from Open-Meteo or local diurnal fallback",
)
def fetch_weather_preview(
    building_id: int,
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
):
    building = get_building_or_404(db, building_id)
    settings = get_settings()
    adapter = OpenMeteoWeatherAdapter()
    return adapter.fetch_hourly_weather(
        latitude=settings.OPEN_METEO_LATITUDE,
        longitude=settings.OPEN_METEO_LONGITUDE,
        building_type=building.building_type,
        start_time=utc_now(),
        hours=12,
    )
