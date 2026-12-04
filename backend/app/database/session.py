from typing import Generator

from sqlalchemy import create_engine, event, text
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session, sessionmaker

from app.core.config import get_settings
from app.core.logging import logger


def _configure_sqlite_pragmas(engine: Engine) -> None:
    @event.listens_for(engine, "connect")
    def _set_sqlite_pragma(dbapi_connection, _connection_record):
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.execute("PRAGMA journal_mode=WAL")
        cursor.close()


def build_engine(database_url: str) -> Engine:
    if database_url.startswith("sqlite"):
        engine = create_engine(
            database_url,
            connect_args={"check_same_thread": False},
            pool_pre_ping=True,
        )
        _configure_sqlite_pragmas(engine)
        return engine

    return create_engine(
        database_url,
        pool_pre_ping=True,
        pool_size=5,
        max_overflow=10,
    )


def create_engine_with_fallback() -> Engine:
    settings = get_settings()
    primary_url = settings.DATABASE_URL
    try:
        engine = build_engine(primary_url)
        if not primary_url.startswith("sqlite"):
            with engine.connect() as conn:
                conn.execute(text("SELECT 1"))
        logger.info("Database connected: %s", primary_url.split("@")[-1])
        return engine
    except Exception as exc:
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
