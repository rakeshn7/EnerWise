from typing import Generator, Optional

from sqlalchemy import text
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session, sessionmaker

from app.core.config import get_settings
from app.core.logging import logger
from app.database.engine_factory import build_engine, normalize_database_url


def create_engine_with_fallback() -> Engine:
    settings = get_settings()
    primary_url = normalize_database_url(settings.DATABASE_URL)
    primary_engine: Optional[Engine] = None
    try:
        primary_engine = build_engine(primary_url)
        if not primary_url.startswith("sqlite"):
            with primary_engine.connect() as conn:
                conn.execute(text("SELECT 1"))
        logger.info("Database connected: %s", primary_url.split("@")[-1])
        return primary_engine
    except Exception as exc:
        if primary_engine is not None:
            primary_engine.dispose()
        if settings.DB_FALLBACK_TO_SQLITE and not primary_url.startswith("sqlite"):
            logger.warning(
                "Primary database unavailable (%s); falling back to SQLite at %s",
                exc,
                settings.SQLITE_FALLBACK_URL,
            )
            return build_engine(settings.SQLITE_FALLBACK_URL)
        raise


engine = create_engine_with_fallback()
SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)


def get_db() -> Generator[Session, None, None]:
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
