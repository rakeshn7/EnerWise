from datetime import datetime
from typing import Annotated

from pydantic import AfterValidator

from app.core.security import ensure_utc

UTCDatetime = Annotated[datetime, AfterValidator(ensure_utc)]
