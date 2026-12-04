from pathlib import PurePosixPath
from fastapi import APIRouter, Depends, File, Form, HTTPException, Request, UploadFile, status

from app.api.deps import authorize_building_access, get_current_user, require_roles
from app.core.config import get_settings
from app.core.security import utc_now
from app.database.session import get_db
from app.integrations.adapters import (
    OpenMeteoWeatherAdapter,
    get_external_integrations_status,
)
from app.integrations.dataset_importer import (
    SUPPORTED_DATASET_SCHEMAS,
    validate_uploaded_csv_bytes,
)
from app.models.user import User
from app.services.security_audit import log_security_event
from sqlalchemy.orm import Session

MAX_CSV_UPLOAD_BYTES = 2 * 1024 * 1024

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
    request: Request,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    building = authorize_building_access(
        db, building_id, current_user, require_write=False, request=request
    )
    settings = get_settings()
    adapter = OpenMeteoWeatherAdapter()
    return adapter.fetch_hourly_weather(
        latitude=settings.OPEN_METEO_LATITUDE,
        longitude=settings.OPEN_METEO_LONGITUDE,
        building_type=building.building_type,
        start_time=utc_now(),
        hours=12,
    )


@router.post(
    "/datasets/validate",
    response_model=dict,
    summary="Safely validate a small uploaded CSV dataset against supported public dataset schemas",
)
async def validate_uploaded_dataset(
    request: Request,
    dataset_format: str = Form(...),
    file: UploadFile = File(...),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("admin", "facility_manager")),
):
    filename = file.filename or ""
    if (
        not filename
        or "\x00" in filename
        or "/" in filename
        or "\\" in filename
        or ".." in filename
        or PurePosixPath(filename).suffix.lower() != ".csv"
    ):
        log_security_event(
            db,
            "invalid_upload_rejected",
            actor_user_id=current_user.id,
            actor_email=current_user.email,
            request=request,
            details=f"Rejected unsafe upload filename: {filename[:120]!r}",
        )
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Only safe .csv filenames without directory paths are accepted.",
        )

    raw_bytes = await file.read(MAX_CSV_UPLOAD_BYTES + 1)
    if len(raw_bytes) > MAX_CSV_UPLOAD_BYTES:
        raise HTTPException(
            status_code=status.HTTP_413_CONTENT_TOO_LARGE,
            detail="Uploaded CSV file exceeds the 2 MB limit.",
        )

    try:
        return validate_uploaded_csv_bytes(raw_bytes, dataset_format)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc))
